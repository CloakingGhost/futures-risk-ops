package com.futuresriskops.simulator.market;

import com.futuresriskops.simulator.kis.H0IFCNT0;

import java.time.LocalTime;
import java.util.OptionalLong;

/**
 * 종목 하나의 체결을 한 건씩 만들어 주는 곳. 시뮬레이터 송출부는 이 인터페이스만 안다.
 *
 * <p>첫 구현은 무작위 행보({@link PriceModel})다. 저장된 체결을 같은 프레임으로 다시 내보내는
 * 리플레이어(Day 16, U6 의 {@code replayer} 모듈)가 두 번째 구현이다. 송출부(지연·끊김·PINGPONG)는 그대로 쓰고,
 * 체결 간격과 끝만 소스가 정할 수 있게 기본 메서드 두 개를 두었다(기존 구현은 고치지 않아도 된다).
 * 한 종목의 소스는 한 번에 한 스레드에서만 부른다.
 */
public interface TradeSource {

    String symbol();

    /** 체결 한 건. {@code now} 는 송출 시각(KST 벽시계)이고, 구현이 체결 시각 필드에 쓸지 정한다. */
    H0IFCNT0.Record next(LocalTime now);

    /**
     * 다음 체결까지 기다릴 시간(나노초). 비어 있으면 송출부가 {@code rate.ticks-per-second}·{@code rate.jitter} 로 정한다.
     * 리플레이어는 기록된 수신 간격 ÷ 배속을 돌려준다. 바로 앞 {@link #next} 뒤에 부른다.
     */
    default OptionalLong nextDelayNanos() {
        return OptionalLong.empty();
    }

    /** true 면 더 보낼 체결이 없다. 송출부가 이 종목의 예약을 멈춘다(그 뒤 조용함). {@link #next} 가 null 이면 이번에는 보내지 않는다. */
    default boolean finished() {
        return false;
    }

    /** 종목 코드로 소스를 만든다. 처음 구독된 종목마다 한 번 부른다. */
    @FunctionalInterface
    interface Factory {
        TradeSource create(String symbol);
    }
}
