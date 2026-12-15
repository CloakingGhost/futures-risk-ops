package com.futuresriskops.replayer;

import com.futuresriskops.simulator.kis.H0IFCNT0;
import com.futuresriskops.simulator.kis.H0IFCNT0.Field;
import com.futuresriskops.simulator.market.TradeSource;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.EnumMap;
import java.util.OptionalLong;
import java.util.concurrent.TimeUnit;

/**
 * 리플레이 파일의 체결을 원래 간격 ÷ 배속으로 내보내는 {@link TradeSource}(Day 1 이 비워 둔 두 번째 구현).
 *
 * <p>collector 가 읽는 9개 필드(종목, 영업시간, 현재가, 체결 수량, 누적거래량, 미결제, 이론가, 베이시스, 괴리율)는 파일 값 그대로다.
 * 나머지 필드는 collector 가 읽지 않아 단순 계산이나 0 으로 채운다(가정: 전일 종가 = 파일 첫 체결 가격, 호가·체결 건수 0).
 * 첫 구독 때 재생이 시작되고, 끝나면 {@link #finished()} 가 true 가 되어 송출부가 이 종목을 멈춘다(그 뒤 조용함).
 */
public final class ReplaySource implements TradeSource {

    /** 일시정지 중에 다시 확인하는 간격. */
    static final long PAUSE_POLL_NANOS = TimeUnit.MILLISECONDS.toNanos(200);
    private static final DateTimeFormatter HHMMSS = DateTimeFormatter.ofPattern("HHmmss");
    private static final long MULTIPLIER = 250_000L; // 원/포인트(코스피200 선물 거래승수)

    private final String symbol;
    private final ReplayFile file;
    private final ReplayControl control;
    private long nextDelayNanos;

    private BigDecimal prevClose;
    private BigDecimal open;
    private BigDecimal high;
    private BigDecimal low;
    private String openHour;
    private String highHour;
    private String lowHour;
    private long startOpenInterest;
    private long accAmount;

    public ReplaySource(String symbol, ReplayFile file, ReplayControl control) {
        this.symbol = symbol;
        this.file = file;
        this.control = control;
        if (file.peek() == null) {
            control.markFinished();
        }
    }

    @Override
    public String symbol() {
        return symbol;
    }

    /** 다음 체결. 일시정지 중이거나 끝났으면 null(이번에는 보낼 것 없음). */
    @Override
    public H0IFCNT0.Record next(LocalTime now) {
        if (control.paused()) {
            nextDelayNanos = PAUSE_POLL_NANOS;
            return null;
        }
        ReplayFile.Row row = file.next();
        if (row == null) {
            control.markFinished();
            return null;
        }
        ReplayFile.Row following = file.peek();
        if (following == null) {
            control.markFinished();
            nextDelayNanos = 0;
        } else {
            nextDelayNanos = delayNanos(following.receivedMs() - row.receivedMs(), control.speed());
        }
        control.countSent();
        return record(row);
    }

    @Override
    public OptionalLong nextDelayNanos() {
        return OptionalLong.of(nextDelayNanos);
    }

    @Override
    public boolean finished() {
        return control.finished();
    }

    /** 원래 간격(밀리초) ÷ 배속. 최대 배속이면 기다리지 않는다. */
    static long delayNanos(long gapMs, double speed) {
        if (gapMs <= 0 || speed >= ReplayControl.MAX_SPEED) {
            return 0;
        }
        return (long) (TimeUnit.MILLISECONDS.toNanos(gapMs) / speed);
    }

    private H0IFCNT0.Record record(ReplayFile.Row r) {
        String hour = r.bsopHour().format(HHMMSS);
        BigDecimal price = r.price();
        if (prevClose == null) {
            prevClose = price;
            open = high = low = price;
            openHour = highHour = lowHour = hour;
            startOpenInterest = r.openInterest();
        }
        if (price.compareTo(high) > 0) {
            high = price;
            highHour = hour;
        }
        if (price.compareTo(low) < 0) {
            low = price;
            lowHour = hour;
        }
        accAmount += price.multiply(BigDecimal.valueOf(MULTIPLIER)).setScale(0, RoundingMode.HALF_UP).longValue() * r.qty();
        BigDecimal diff = price.subtract(prevClose);

        EnumMap<Field, String> v = new EnumMap<>(Field.class);
        v.put(Field.FUTS_SHRN_ISCD, symbol);
        v.put(Field.BSOP_HOUR, hour);
        v.put(Field.FUTS_PRDY_VRSS, num(diff));
        v.put(Field.PRDY_VRSS_SIGN, sign(price, prevClose));
        v.put(Field.FUTS_PRDY_CTRT, num(diff.multiply(BigDecimal.valueOf(100)).divide(prevClose, 2, RoundingMode.HALF_UP)));
        v.put(Field.FUTS_PRPR, num(price));
        v.put(Field.FUTS_OPRC, num(open));
        v.put(Field.FUTS_HGPR, num(high));
        v.put(Field.FUTS_LWPR, num(low));
        v.put(Field.LAST_CNQN, Integer.toString(r.qty()));
        v.put(Field.ACML_VOL, Long.toString(r.accVolume()));
        v.put(Field.ACML_TR_PBMN, Long.toString(accAmount));
        v.put(Field.HTS_THPR, num(r.theoreticalPrice() != null ? r.theoreticalPrice() : price));
        v.put(Field.MRKT_BASIS, num(r.marketBasis() != null ? r.marketBasis() : BigDecimal.ZERO));
        v.put(Field.DPRT, num(r.disparityRate() != null ? r.disparityRate() : BigDecimal.ZERO));
        v.put(Field.NMSC_FCTN_STPL_PRC, num(price));
        v.put(Field.FMSC_FCTN_STPL_PRC, num(price));
        v.put(Field.SPEAD_PRC, "0.00");
        v.put(Field.HTS_OTST_STPL_QTY, Long.toString(r.openInterest()));
        v.put(Field.OTST_STPL_QTY_ICDC, Long.toString(r.openInterest() - startOpenInterest));
        v.put(Field.OPRC_HOUR, openHour);
        v.put(Field.OPRC_VRSS_PRPR_SIGN, sign(price, open));
        v.put(Field.OPRC_VRSS_NMIX_PRPR, num(price.subtract(open)));
        v.put(Field.HGPR_HOUR, highHour);
        v.put(Field.HGPR_VRSS_PRPR_SIGN, sign(price, high));
        v.put(Field.HGPR_VRSS_NMIX_PRPR, num(price.subtract(high)));
        v.put(Field.LWPR_HOUR, lowHour);
        v.put(Field.LWPR_VRSS_PRPR_SIGN, sign(price, low));
        v.put(Field.LWPR_VRSS_NMIX_PRPR, num(price.subtract(low)));
        v.put(Field.SHNU_RATE, "0.00");
        v.put(Field.CTTR, "0.00");
        v.put(Field.ESDG, "0.00");
        v.put(Field.OTST_STPL_RGBF_QTY_ICDC, "0");
        v.put(Field.THPR_BASIS, "0.00");
        v.put(Field.FUTS_ASKP1, num(price));
        v.put(Field.FUTS_BIDP1, num(price));
        v.put(Field.ASKP_RSQN1, "0");
        v.put(Field.BIDP_RSQN1, "0");
        v.put(Field.SELN_CNTG_CSNU, "0");
        v.put(Field.SHNU_CNTG_CSNU, "0");
        v.put(Field.NTBY_CNTG_CSNU, "0");
        v.put(Field.SELN_CNTG_SMTN, "0");
        v.put(Field.SHNU_CNTG_SMTN, "0");
        v.put(Field.TOTAL_ASKP_RSQN, "0");
        v.put(Field.TOTAL_BIDP_RSQN, "0");
        v.put(Field.PRDY_VOL_VRSS_ACML_VOL_RATE, "0.00");
        v.put(Field.DSCS_BLTR_ACML_QTY, "0");
        v.put(Field.DYNM_MXPR, num(prevClose.multiply(new BigDecimal("1.1"))));
        v.put(Field.DYNM_LLAM, num(prevClose.multiply(new BigDecimal("0.9"))));
        v.put(Field.DYNM_PRC_LIMT_YN, "0");

        String[] ordered = new String[H0IFCNT0.FIELD_COUNT];
        for (Field f : Field.values()) {
            ordered[f.ordinal()] = v.get(f);
        }
        return new H0IFCNT0.Record(ordered);
    }

    private static String sign(BigDecimal current, BigDecimal reference) {
        int c = current.compareTo(reference);
        return c > 0 ? "2" : c < 0 ? "5" : "3";
    }

    private static String num(BigDecimal d) {
        BigDecimal r = d.setScale(2, RoundingMode.HALF_UP);
        return r.signum() == 0 ? "0.00" : r.toPlainString();
    }
}
