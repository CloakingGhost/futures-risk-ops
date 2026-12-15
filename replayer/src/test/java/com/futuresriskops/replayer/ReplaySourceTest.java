package com.futuresriskops.replayer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.futuresriskops.simulator.kis.H0IFCNT0;
import com.futuresriskops.simulator.kis.H0IFCNT0.Field;
import java.io.IOException;
import java.nio.file.Path;
import java.time.LocalTime;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;

/** 값은 모두 손으로 만든 합성값이다(src/test/resources/synthetic-small.csv). */
class ReplaySourceTest {

    private static final LocalTime ANY = LocalTime.NOON;

    static ReplaySource source(ReplayControl control) throws IOException {
        return new ReplaySource("A01612", ReplayFile.open(Path.of("src/test/resources/synthetic-small.csv")), control);
    }

    static long ms(long n) {
        return TimeUnit.MILLISECONDS.toNanos(n);
    }

    @Test
    void gapsAreTheRecordedGapsDividedBySpeed() throws IOException {
        ReplayControl control = new ReplayControl(1);
        ReplaySource s = source(control);
        s.next(ANY);
        assertEquals(0, s.nextDelayNanos().getAsLong()); // 같은 밀리초
        s.next(ANY);
        assertEquals(ms(100), s.nextDelayNanos().getAsLong());
        control.setSpeed(10); // 실행 중에 바꾸면 다음 간격부터
        s.next(ANY);
        assertEquals(ms(10), s.nextDelayNanos().getAsLong());
        control.setSpeed(ReplayControl.MAX_SPEED);
        s.next(ANY);
        assertEquals(0, s.nextDelayNanos().getAsLong());
        assertFalse(s.finished());
        assertNotNull(s.next(ANY));
        assertTrue(s.finished()); // 마지막 줄을 보내면 끝
        assertNull(s.next(ANY));
    }

    @Test
    void theNineFieldsTheCollectorReadsAreTheFileValues() throws IOException {
        ReplaySource s = source(new ReplayControl(1));
        H0IFCNT0.Record r = s.next(ANY);
        H0IFCNT0.Record back = H0IFCNT0.parseFrame(r.toFrame());
        assertEquals("A01612", back.get(Field.FUTS_SHRN_ISCD));
        assertEquals("090000", back.get(Field.BSOP_HOUR));
        assertEquals("400.05", back.get(Field.FUTS_PRPR));
        assertEquals("2", back.get(Field.LAST_CNQN));
        assertEquals("2", back.get(Field.ACML_VOL));
        assertEquals("100", back.get(Field.HTS_OTST_STPL_QTY));
        assertEquals("400.10", back.get(Field.HTS_THPR));
        assertEquals("0.27", back.get(Field.MRKT_BASIS));
        assertEquals("0.02", back.get(Field.DPRT));
        // 야간 프레임(49필드)도 만들 수 있다
        assertEquals(H0IFCNT0.NIGHT_FIELD_COUNT, r.toNightFrame().split("\\|")[3].split("\\^", -1).length);
        s.next(ANY);
        H0IFCNT0.Record third = s.next(ANY); // 베이시스 빈 칸 → 이론가는 현재가, 베이시스·괴리율 0
        assertEquals("400.00", third.get(Field.HTS_THPR));
        assertEquals("0.00", third.get(Field.MRKT_BASIS));
        assertEquals("400.10", third.get(Field.FUTS_HGPR));
        assertEquals("400.00", third.get(Field.FUTS_LWPR));
    }

    @Test
    void pauseSendsNothingAndPollsThenResumesWhereItStopped() throws IOException {
        ReplayControl control = new ReplayControl(1);
        ReplaySource s = source(control);
        s.next(ANY);
        control.pause();
        assertNull(s.next(ANY));
        assertEquals(ReplaySource.PAUSE_POLL_NANOS, s.nextDelayNanos().getAsLong());
        control.resume();
        assertEquals("3", s.next(ANY).get(Field.ACML_VOL));
        assertEquals(2, control.sent());
    }

    @Test
    void speedIsLimited() {
        assertThrows(IllegalArgumentException.class, () -> new ReplayControl(0));
        assertThrows(IllegalArgumentException.class, () -> new ReplayControl(1001));
        assertThrows(IllegalArgumentException.class, () -> new ReplayControl(Double.NaN));
        assertEquals(0, ReplaySource.delayNanos(-5, 1));
    }
}
