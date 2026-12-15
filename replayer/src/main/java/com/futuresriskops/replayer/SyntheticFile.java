package com.futuresriskops.replayer;

import com.futuresriskops.simulator.config.SimulatorConfig;
import com.futuresriskops.simulator.kis.H0IFCNT0;
import com.futuresriskops.simulator.kis.H0IFCNT0.Field;
import com.futuresriskops.simulator.market.PriceModel;

import java.io.IOException;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.Map;
import java.util.Random;
import java.util.zip.GZIPOutputStream;

/**
 * 합성 리플레이 파일을 만든다(시험·데모·공개용, 첫 줄 {@code # synthetic}). 값은 시뮬레이터 {@link PriceModel} 의 무작위 걸음이다.
 * {@code deploy/replay/export-session.sh --synthetic} 이 {@code ./gradlew :replayer:synthesize} 로 부른다.
 * <pre>--out=경로(.csv 또는 .csv.gz) --minutes=60 --seed=42 --rate=4</pre>
 * 수신 시각은 실제 날짜가 아닌 고정 기준(1_000_000_000_000 ms)에서 센다. 영업시간은 09:00:00 부터.
 */
public final class SyntheticFile {

    static final String SYMBOL = "A01703";
    static final long EPOCH_MS = 1_000_000_000_000L;
    private static final DateTimeFormatter HHMMSS = DateTimeFormatter.ofPattern("HHmmss");

    private SyntheticFile() {
    }

    public static void main(String[] args) throws IOException {
        Path out = null;
        int minutes = 60;
        long seed = 42;
        double rate = 4;
        for (String a : args) {
            String v = a.substring(a.indexOf('=') + 1);
            if (a.startsWith("--out=")) {
                out = Path.of(v);
            } else if (a.startsWith("--minutes=")) {
                minutes = Integer.parseInt(v);
            } else if (a.startsWith("--seed=")) {
                seed = Long.parseLong(v);
            } else if (a.startsWith("--rate=")) {
                rate = Double.parseDouble(v);
            } else {
                throw new IllegalArgumentException("unknown option: " + a);
            }
        }
        if (out == null || minutes < 1 || minutes > 400 || rate <= 0 || rate > 100) {
            System.err.println("usage: --out=<file.csv[.gz]> [--minutes=1..400] [--seed=N] [--rate=0..100]");
            System.exit(2);
        }
        long rows = write(out, minutes, seed, rate);
        System.out.println("synthetic replay file: " + rows + " rows, " + minutes + " min");
    }

    static long write(Path out, int minutes, long seed, double rate) throws IOException {
        SimulatorConfig cfg = SimulatorConfig.load(new String[] {"--price.seed=" + seed}, Map.of());
        PriceModel model = new PriceModel(SYMBOL, cfg.price());
        Random rng = new Random(seed);
        long endMs = minutes * 60_000L;
        long rows = 0;
        try (OutputStream raw = Files.newOutputStream(out);
             OutputStream os = out.toString().endsWith(".gz") ? new GZIPOutputStream(raw) : raw;
             Writer w = new OutputStreamWriter(os, StandardCharsets.UTF_8)) {
            w.write("# synthetic\n# 시뮬레이터 PriceModel 이 만든 합성값이다(실제 체결 아님). seed=" + seed + "\n# symbol=" + SYMBOL + "\n");
            w.write(ReplayFile.HEADER + "\n");
            for (long t = 0; t < endMs; t += Math.max(1, (long) (-Math.log(1 - rng.nextDouble()) * 1000 / rate))) {
                LocalTime bsop = LocalTime.of(9, 0).plusNanos(t * 1_000_000L);
                H0IFCNT0.Record r = model.next(bsop);
                w.write(String.join(",",
                        Long.toString(EPOCH_MS + t),
                        bsop.format(HHMMSS),
                        r.get(Field.FUTS_PRPR),
                        r.get(Field.LAST_CNQN),
                        r.get(Field.ACML_VOL),
                        r.get(Field.HTS_OTST_STPL_QTY),
                        r.get(Field.HTS_THPR),
                        r.get(Field.MRKT_BASIS),
                        r.get(Field.DPRT)));
                w.write('\n');
                rows++;
            }
        }
        return rows;
    }
}
