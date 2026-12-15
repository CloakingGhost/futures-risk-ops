package com.futuresriskops.replayer;

import java.io.BufferedReader;
import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.UncheckedIOException;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.Optional;
import java.util.zip.GZIPInputStream;

/**
 * 리플레이 파일(CSV, .gz 이면 압축 해제)을 한 줄씩 읽는다. 전체를 메모리에 올리지 않는다.
 *
 * <p>형식(deploy/replay/export-session.sh 가 만든다):
 * <pre>
 * # synthetic                      ← 합성 파일이면 이 줄(저장소 안 파일은 반드시)
 * # symbol=A01612                  ← 종목 코드(선택)
 * received_ms,bsop_hour,price,qty,acc_volume,open_interest,theoretical_price,market_basis,disparity_rate
 * 1797300000123,090000,400.05,2,2,100,400.10,0.27,0.02
 * </pre>
 * {@code received_ms} 는 원래 수신 시각(유닉스 밀리초)이고 재생 간격은 이 값의 차이로 정한다({@code traded_at} 은 초 단위라 같은
 * 초에 몰린 체결의 간격을 모른다). 뒤 세 열은 비어 있어도 된다(V6 이전 행). 행은 {@code received_ms} 순이어야 한다.
 * 깨진 줄은 줄 번호와 함께 거절한다(값은 메시지에 넣지 않는다).
 */
public final class ReplayFile implements Closeable {

    public static final String HEADER =
            "received_ms,bsop_hour,price,qty,acc_volume,open_interest,theoretical_price,market_basis,disparity_rate";
    private static final DateTimeFormatter HHMMSS = DateTimeFormatter.ofPattern("HHmmss");

    /** 파일 한 줄. 가격류는 문자열 그대로가 아니라 숫자로 검증한 값이다. */
    public record Row(long receivedMs, LocalTime bsopHour, BigDecimal price, int qty, long accVolume,
                      long openInterest, BigDecimal theoreticalPrice, BigDecimal marketBasis, BigDecimal disparityRate) {
    }

    private final BufferedReader reader;
    private final boolean synthetic;
    private final Optional<String> symbol;
    private long lineNo;
    private long lastReceivedMs = Long.MIN_VALUE;
    private Row pending;

    private ReplayFile(BufferedReader reader) throws IOException {
        this.reader = reader;
        boolean syn = false;
        String sym = null;
        String line;
        while (true) {
            line = reader.readLine();
            lineNo++;
            if (line == null) {
                throw new IllegalArgumentException("replay file has no header line");
            }
            if (line.startsWith("#")) {
                String c = line.substring(1).trim();
                if (c.equals("synthetic")) {
                    syn = true;
                } else if (c.startsWith("symbol=")) {
                    sym = c.substring("symbol=".length()).trim();
                    if (!sym.matches("[A-Z0-9]{1,12}")) {
                        throw new IllegalArgumentException("line " + lineNo + ": bad symbol comment");
                    }
                }
                continue;
            }
            break;
        }
        if (!line.trim().equals(HEADER)) {
            throw new IllegalArgumentException("line " + lineNo + ": header must be '" + HEADER + "'");
        }
        this.synthetic = syn;
        this.symbol = Optional.ofNullable(sym);
    }

    public static ReplayFile open(Path path) throws IOException {
        InputStream in = Files.newInputStream(path);
        try {
            if (path.getFileName().toString().endsWith(".gz")) {
                in = new GZIPInputStream(in);
            }
            return new ReplayFile(new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8)));
        } catch (IOException | RuntimeException e) {
            in.close();
            throw e;
        }
    }

    static ReplayFile of(BufferedReader reader) throws IOException {
        return new ReplayFile(reader);
    }

    public boolean synthetic() {
        return synthetic;
    }

    public Optional<String> symbol() {
        return symbol;
    }

    /** 다음 줄을 보기만 한다(꺼내지 않음). 끝이면 null. */
    public Row peek() {
        if (pending == null) {
            pending = read();
        }
        return pending;
    }

    /** 다음 줄을 꺼낸다. 끝이면 null. */
    public Row next() {
        Row r = peek();
        pending = null;
        return r;
    }

    private Row read() {
        String line;
        try {
            do {
                line = reader.readLine();
                lineNo++;
            } while (line != null && (line.isBlank() || line.startsWith("#")));
        } catch (IOException e) {
            throw new UncheckedIOException("cannot read replay file at line " + lineNo, e);
        }
        if (line == null) {
            return null;
        }
        String[] f = line.split(",", -1);
        if (f.length != 9) {
            throw new IllegalArgumentException("line " + lineNo + ": expected 9 columns, got " + f.length);
        }
        try {
            long receivedMs = Long.parseLong(f[0].trim());
            if (receivedMs < lastReceivedMs) {
                throw new IllegalArgumentException("line " + lineNo + ": received_ms goes backwards (sort the file)");
            }
            lastReceivedMs = receivedMs;
            Row row = new Row(receivedMs, LocalTime.parse(f[1].trim(), HHMMSS), new BigDecimal(f[2].trim()),
                    Integer.parseInt(f[3].trim()), Long.parseLong(f[4].trim()), Long.parseLong(f[5].trim()),
                    optional(f[6]), optional(f[7]), optional(f[8]));
            if (row.qty() < 0 || row.accVolume() < 0 || row.openInterest() < 0 || row.price().signum() <= 0) {
                throw new IllegalArgumentException("line " + lineNo + ": negative quantity or non-positive price");
            }
            return row;
        } catch (NumberFormatException | DateTimeParseException e) {
            // 값은 메시지에 넣지 않는다(실제 체결일 수 있다)
            throw new IllegalArgumentException("line " + lineNo + ": not a number or time where one is expected");
        }
    }

    private static BigDecimal optional(String s) {
        String t = s.trim();
        return t.isEmpty() ? null : new BigDecimal(t);
    }

    public long lineNumber() {
        return lineNo;
    }

    @Override
    public void close() throws IOException {
        reader.close();
    }
}
