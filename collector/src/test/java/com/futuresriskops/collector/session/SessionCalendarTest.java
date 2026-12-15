package com.futuresriskops.collector.session;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZonedDateTime;
import org.junit.jupiter.api.Test;

/**
 * 세션 캘린더 규칙. 날짜 기준: 2026-10-30 은 금요일, 2026-12-25(테스트 휴장일)도 금요일.
 * 야간장 거래일 = 다음 거래일 은 가정이다(설정 night_trade_date 로 바꾼다).
 */
class SessionCalendarTest {

    private final SessionCalendar cal = TestCalendars.fixed();

    private static Instant kst(String dateTime) {
        return ZonedDateTime.parse(dateTime + "+09:00[Asia/Seoul]").toInstant();
    }

    private static LocalDate d(String s) {
        return LocalDate.parse(s);
    }

    private SessionCalendar.Placement at(String dateTime) {
        return cal.classify(ZonedDateTime.parse(dateTime + "+09:00[Asia/Seoul]"));
    }

    // ------------------------------------------------------------------ 거래일·세션

    @Test
    void dayTradeBelongsToItsOwnDate() {
        var p = at("2026-10-28T09:00:01");
        assertEquals(TradingSession.DAY, p.session());
        assertEquals(d("2026-10-28"), p.tradeDate());
    }

    @Test
    void nightTradeBeforeMidnightBelongsToTheNextTradingDay() {
        var p = at("2026-10-27T18:00:00");
        assertEquals(TradingSession.NIGHT, p.session());
        assertEquals(d("2026-10-28"), p.tradeDate());
    }

    @Test
    void nightTradeAfterMidnightBelongsToTheSameNightAsBeforeMidnight() {
        assertEquals(at("2026-10-27T23:59:59").tradeDate(), at("2026-10-28T00:00:00").tradeDate());
        var p = at("2026-10-28T05:59:59");
        assertEquals(TradingSession.NIGHT, p.session());
        assertEquals(d("2026-10-28"), p.tradeDate());
    }

    @Test
    void midnightCrossingUsesTheTradeTimeNotTheReceiveTime() {
        var p = cal.place(LocalTime.of(23, 59, 59), kst("2026-10-28T00:00:01"));
        assertEquals(kst("2026-10-27T23:59:59"), p.tradedAt().toInstant());
        assertEquals(TradingSession.NIGHT, p.session());
        assertEquals(d("2026-10-28"), p.tradeDate());
        // 반대로 자정 직후 체결을 자정 직전 수신 시각으로 받는 일(시계 어긋남)은 다음 날 체결로 본다
        var q = cal.place(LocalTime.of(0, 0, 1), kst("2026-10-27T23:59:58"));
        assertEquals(kst("2026-10-28T00:00:01"), q.tradedAt().toInstant());
    }

    @Test
    void fridayNightRunsUntilSaturdaySixAndBelongsToMonday() {
        assertEquals(d("2026-11-02"), at("2026-10-30T18:00:00").tradeDate());
        var sat = at("2026-10-31T05:59:59");
        assertEquals(TradingSession.NIGHT, sat.session());
        assertEquals(d("2026-11-02"), sat.tradeDate());
        assertTrue(cal.isOpen(kst("2026-10-31T05:59:59")));
        assertFalse(cal.isOpen(kst("2026-10-31T06:00:00")));
        assertFalse(cal.isOpen(kst("2026-10-31T18:30:00")), "no night session on Saturday evening");
        assertFalse(cal.isOpen(kst("2026-11-01T10:00:00")), "Sunday");
    }

    // 야간 종가 단일가 체결은 마감 시각 정각(06:00:00)에 찍힌다(2026-11-18 실전에서 관찰, 아래 값은 합성).
    // 세션 구간(isOpen)은 마감을 포함하지 않지만, 체결은 그 마감 체결이 속한 야간장으로 분류해야 한다.

    @Test
    void theClosingAuctionTickStampedExactlyAtNightCloseBelongsToThatNight() {
        var closing = at("2026-10-28T06:00:00");
        assertEquals(TradingSession.NIGHT, closing.session());
        assertEquals(d("2026-10-28"), closing.tradeDate());
        assertEquals(at("2026-10-28T05:59:59").tradeDate(), closing.tradeDate());
    }

    @Test
    void theClosingTickIsStillInTheSameSecondWhenItCarriesFractions() {
        var p = cal.classify(ZonedDateTime.parse("2026-10-28T06:00:00.500+09:00[Asia/Seoul]"));
        assertEquals(TradingSession.NIGHT, p.session());
    }

    @Test
    void theSecondAfterTheNightClosesIsDayAgain() {
        var p = at("2026-10-28T06:00:01");
        assertEquals(TradingSession.DAY, p.session());
        assertEquals(d("2026-10-28"), p.tradeDate());
    }

    @Test
    void theFridayNightClosingTickOnSaturdayBelongsToMonday() {
        var p = at("2026-10-31T06:00:00");
        assertEquals(TradingSession.NIGHT, p.session());
        assertEquals(d("2026-11-02"), p.tradeDate(), "it must not become a Saturday trade date");
    }

    @Test
    void theDayClosingAuctionTickStaysInTheDaySession() {
        var p = at("2026-10-28T15:45:00");
        assertEquals(TradingSession.DAY, p.session());
        assertEquals(d("2026-10-28"), p.tradeDate());
    }

    @Test
    void placeKeepsTheClosingTickInTheNightEvenWhenItIsReceivedASecondLater() {
        var p = cal.place(LocalTime.of(6, 0, 0), kst("2026-10-28T06:00:01"));
        assertEquals(kst("2026-10-28T06:00:00"), p.tradedAt().toInstant());
        assertEquals(TradingSession.NIGHT, p.session());
        assertEquals(d("2026-10-28"), p.tradeDate());
    }

    @Test
    void nightBeforeAHolidaySkipsToTheTradingDayAfterIt() {
        // 12/24(목) 야간장 → 12/25 휴장, 12/26·27 주말 → 12/28(월)
        assertEquals(d("2026-12-28"), at("2026-12-24T20:00:00").tradeDate());
        assertEquals(d("2026-12-28"), at("2026-12-25T03:00:00").tradeDate());
        assertTrue(cal.isOpen(kst("2026-12-25T03:00:00")), "the night that started on the 24th still runs");
    }

    @Test
    void holidayHasNoSessionsAndTheDayAfterIsNormal() {
        assertFalse(cal.isOpen(kst("2026-12-25T10:00:00")));
        assertFalse(cal.isOpen(kst("2026-12-25T20:00:00")));
        assertTrue(cal.isOpen(kst("2026-12-28T08:45:00")));
        var p = at("2026-12-28T09:00:00");
        assertEquals(TradingSession.DAY, p.session());
        assertEquals(d("2026-12-28"), p.tradeDate());
    }

    @Test
    void openDateRuleKeepsFridayNightOnFriday() {
        SessionCalendar openDate = TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("night_trade_date: next_trading_day", "night_trade_date: open_date"));
        var p = openDate.classify(ZonedDateTime.parse("2026-10-31T02:00:00+09:00[Asia/Seoul]"));
        assertEquals(TradingSession.NIGHT, p.session());
        assertEquals(d("2026-10-30"), p.tradeDate());
    }

    // ------------------------------------------------------------------ 세션 안인가

    @Test
    void sessionBoundariesIncludeOpenAndExcludeClose() {
        assertFalse(cal.isOpen(kst("2026-10-28T08:44:59")));
        assertTrue(cal.isOpen(kst("2026-10-28T08:45:00")));
        assertTrue(cal.isOpen(kst("2026-10-28T15:44:59")));
        assertFalse(cal.isOpen(kst("2026-10-28T15:45:00")));
        assertFalse(cal.isOpen(kst("2026-10-28T17:59:59")));
        assertTrue(cal.isOpen(kst("2026-10-28T18:00:00")));
    }

    @Test
    void sessionAtTellsWhichWindow() {
        var w = cal.sessionAt(kst("2026-10-31T01:00:00")).orElseThrow();
        assertEquals(TradingSession.NIGHT, w.session());
        assertEquals(d("2026-10-30"), w.openDate());
        assertEquals(d("2026-11-02"), w.tradeDate());
        assertEquals(kst("2026-10-31T06:00:00"), w.close().toInstant());
    }

    @Test
    void connectsOneMinuteBeforeOpenAndDisconnectsAtClose() {
        Duration lead = Duration.ofMinutes(1);
        assertFalse(cal.shouldBeConnected(kst("2026-10-28T08:43:59"), lead));
        assertTrue(cal.shouldBeConnected(kst("2026-10-28T08:44:00"), lead));
        assertTrue(cal.shouldBeConnected(kst("2026-10-28T15:44:59"), lead));
        assertFalse(cal.shouldBeConnected(kst("2026-10-28T15:45:00"), lead));
        assertTrue(cal.shouldBeConnected(kst("2026-10-28T17:59:00"), lead));
        assertFalse(cal.shouldBeConnected(kst("2026-10-31T06:00:00"), lead));
    }

    @Test
    void nextOpenFindsTheNextSession() {
        var w = cal.nextOpen(kst("2026-10-30T15:50:00")).orElseThrow();
        assertEquals(TradingSession.NIGHT, w.session());
        assertEquals(kst("2026-10-30T18:00:00"), w.open().toInstant());

        var monday = cal.nextOpen(kst("2026-10-31T07:00:00")).orElseThrow();
        assertEquals(TradingSession.DAY, monday.session());
        assertEquals(kst("2026-11-02T08:45:00"), monday.open().toInstant());

        assertEquals(kst("2026-12-28T08:45:00"),
                cal.nextOpen(kst("2026-12-25T07:00:00")).orElseThrow().open().toInstant());
        // 지금 열려 있으면 그다음 세션
        assertEquals(kst("2026-10-28T18:00:00"),
                cal.nextOpen(kst("2026-10-28T10:00:00")).orElseThrow().open().toInstant());
    }

    // ------------------------------------------------------------------ 특수 개장

    @Test
    void weekendOverrideThatOpensASessionIsASpecialTradingDay() {
        // U6 리플레이 캘린더(deploy/replay/calendar.sh)처럼 주말·하루 종일을 연다. 2026-12-19 는 토요일
        SessionCalendar replay = TestCalendars.fromYaml(TestCalendars.FIXED.replace("overrides:\n", """
                overrides:
                  - date: 2026-12-19
                    reason: replay drill
                    day: { open: "00:00", close: "23:59" }
                    night: closed
                  - date: 2026-12-20
                    reason: closed both
                    day: closed
                    night: closed
                  - date: 2026-12-25
                    reason: holiday wins
                    day: { open: "00:00", close: "23:59" }
                """));
        assertTrue(replay.isTradingDay(d("2026-12-19")));
        assertTrue(replay.isOpen(kst("2026-12-19T03:00:00")));
        assertTrue(replay.isOpen(kst("2026-12-19T21:00:00")));
        assertEquals(TradingSession.DAY, replay.sessionAt(kst("2026-12-19T21:00:00")).orElseThrow().session());
        assertFalse(replay.isTradingDay(d("2026-12-20")));
        assertFalse(replay.isTradingDay(d("2026-12-25")));
        assertFalse(replay.isOpen(kst("2026-12-25T12:00:00")));
        // 덮어쓰기가 없는 주말은 그대로 닫힘
        assertFalse(cal.isTradingDay(d("2026-12-19")));
    }

    @Test
    void overrideMovesTheDaySession() {
        assertFalse(cal.isOpen(kst("2026-11-19T09:00:00")));
        assertTrue(cal.isOpen(kst("2026-11-19T09:45:00")));
        assertTrue(cal.isOpen(kst("2026-11-19T16:44:59")));
        assertFalse(cal.isOpen(kst("2026-11-19T16:45:00")));
        assertTrue(cal.isOpen(kst("2026-11-19T18:00:00")), "night session is unchanged");
    }

    @Test
    void overrideCanCloseOneSession() {
        assertTrue(cal.isOpen(kst("2026-11-20T10:00:00")));
        assertFalse(cal.isOpen(kst("2026-11-20T20:00:00")));
        assertEquals(kst("2026-11-23T08:45:00"),
                cal.nextOpen(kst("2026-11-20T16:00:00")).orElseThrow().open().toInstant());
    }

    // ------------------------------------------------------------------ 종가 단일가

    @Test
    void theDayClosingAuctionIsTheLastTenMinutesOfTheSession() {
        assertFalse(cal.inClosingAuction(kst("2026-10-28T15:34:59")));
        assertTrue(cal.inClosingAuction(kst("2026-10-28T15:35:00")));
        assertTrue(cal.inClosingAuction(kst("2026-10-28T15:44:59")));
        assertFalse(cal.inClosingAuction(kst("2026-10-28T15:45:00")), "the session is closed");
        assertFalse(cal.inClosingAuction(kst("2026-10-28T10:00:00")));
    }

    @Test
    void theNightClosingAuctionIsTheLastTenMinutesOfTheNight() {
        assertFalse(cal.inClosingAuction(kst("2026-10-28T05:49:59")));
        assertTrue(cal.inClosingAuction(kst("2026-10-28T05:50:00")));
        assertTrue(cal.inClosingAuction(kst("2026-10-28T05:59:59")));
        assertFalse(cal.inClosingAuction(kst("2026-10-28T06:00:00")));
        // 금요일 야간장은 토요일 아침에 끝난다
        assertTrue(cal.inClosingAuction(kst("2026-10-31T05:55:00")));
        assertFalse(cal.inClosingAuction(kst("2026-11-01T05:55:00")), "no night session on Saturday evening");
    }

    @Test
    void theClosingAuctionMovesWithAnOverriddenClose() {
        // 11/19 는 16:45 마감: 2026-11-19 에 고정 시각 규칙이 오탐을 낸 경우다
        assertFalse(cal.inClosingAuction(kst("2026-11-19T15:40:00")), "the normal auction time is ordinary trading");
        assertFalse(cal.inClosingAuction(kst("2026-11-19T16:34:59")));
        assertTrue(cal.inClosingAuction(kst("2026-11-19T16:35:00")));
        assertTrue(cal.inClosingAuction(kst("2026-11-19T16:44:59")));
        assertFalse(cal.inClosingAuction(kst("2026-11-19T16:45:00")));
    }

    @Test
    void closedSessionsHaveNoClosingAuction() {
        assertFalse(cal.inClosingAuction(kst("2026-12-25T15:40:00")), "holiday");
        assertFalse(cal.inClosingAuction(kst("2026-10-31T15:40:00")), "Saturday");
        assertFalse(cal.inClosingAuction(kst("2026-11-21T05:55:00")), "the 11/20 night session is closed");
    }

    @Test
    void theAuctionLengthComesFromTheCalendar() {
        SessionCalendar five = TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("closing_auction_minutes: 10", "closing_auction_minutes: 5"));
        assertFalse(five.inClosingAuction(kst("2026-10-28T15:39:59")));
        assertTrue(five.inClosingAuction(kst("2026-10-28T15:40:00")));
    }

    @Test
    void aMissingOrOutOfRangeAuctionLengthFailsAtStartup() {
        assertThrows(IllegalArgumentException.class, () -> TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("closing_auction_minutes: 10\n", "")));
        for (String bad : new String[] {"0", "-1", "31", "ten", "10.5", "\"10\""}) {
            assertThrows(IllegalArgumentException.class, () -> TestCalendars.fromYaml(
                    TestCalendars.FIXED.replace("closing_auction_minutes: 10", "closing_auction_minutes: " + bad)), bad);
        }
    }

    /** 실제 설정 파일: 평일·야간·수능일(주간 마감 16:45) 종가 단일가. */
    @Test
    void repositoryCalendarHasTheClosingAuctions() {
        SessionCalendar real = TestCalendars.standard();
        assertTrue(real.inClosingAuction(kst("2026-12-01T15:35:00")));
        assertFalse(real.inClosingAuction(kst("2026-12-01T15:34:59")));
        assertTrue(real.inClosingAuction(kst("2026-12-02T05:50:00")));
        assertTrue(real.inClosingAuction(kst("2026-11-19T16:40:00")));
        assertFalse(real.inClosingAuction(kst("2026-11-19T15:40:00")));
    }

    // ------------------------------------------------------------------ YAML

    @Test
    void repositoryCalendarFileLoads() {
        SessionCalendar real = TestCalendars.standard();
        assertTrue(real.isOpen(kst("2026-10-29T10:00:00")));
        assertFalse(real.isTradingDay(d("2026-12-25")));
    }

    /** 수능일(2026-11-19): 주간 09:45~16:45, 야간은 19:00 개장·06:00 마감(2026-11-05 보도, KRX 원문 공지는 미확인). 실제 설정 파일로 본다. */
    @Test
    void repositoryCalendarHasTheCsatDayHours() {
        SessionCalendar real = TestCalendars.standard();
        // 주간
        assertFalse(real.isOpen(kst("2026-11-19T08:45:00")), "normal opening time is not open on the exam day");
        assertTrue(real.isOpen(kst("2026-11-19T09:45:00")));
        assertFalse(real.isOpen(kst("2026-11-19T16:45:00")));
        // 야간: 개장만 1시간 늦고 마감은 평소와 같다
        assertFalse(real.isOpen(kst("2026-11-19T18:30:00")), "the exam-day night session opens at 19:00");
        assertTrue(real.isOpen(kst("2026-11-19T19:00:00")));
        assertTrue(real.isOpen(kst("2026-11-20T05:59:59")));
        assertFalse(real.isOpen(kst("2026-11-20T06:00:00")));
        // 전날 야간장은 평소대로 18:00 에 열려 11/19 06:00 에 끝난다
        assertTrue(real.isOpen(kst("2026-11-18T18:00:00")));
        assertFalse(real.isOpen(kst("2026-11-19T06:00:00")));
        // 다음 날은 평소대로
        assertTrue(real.isOpen(kst("2026-11-20T08:45:00")));
    }

    @Test
    void badCalendarsFailAtStartup() {
        assertThrows(IllegalArgumentException.class,
                () -> TestCalendars.fromYaml(TestCalendars.FIXED + "extra: 1\n"));
        assertThrows(IllegalArgumentException.class,
                () -> TestCalendars.fromYaml(TestCalendars.FIXED.replace("\"08:45\"", "\"8.45\"")));
        assertThrows(IllegalArgumentException.class, () -> TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("next_trading_day", "someday")));
        assertThrows(IllegalArgumentException.class, () -> TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("2026-12-25", "2026-13-25")));
        assertThrows(IllegalArgumentException.class, () -> TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("close: \"06:00\"", "close: \"20:00\"")));
    }

    @Test
    void anNightThatClosesWhenTheDayOpensIsRejected() {
        // 야간 마감 정각(1초)까지 야간으로 분류하므로, 주간 개장이 같거나 이르면 개장 체결이 야간이 된다
        assertThrows(IllegalArgumentException.class, () -> TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("close: \"06:00\"", "close: \"08:45\"")));
        assertThrows(IllegalArgumentException.class, () -> TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("close: \"06:00\"", "close: \"08:44:59\"")));
        // 개장 1초 전에 닫는 설정까지는 허용한다(마감 정각 1초 구간이 개장 1초 전에 끝난다)
        assertTrue(TestCalendars.fromYaml(
                TestCalendars.FIXED.replace("close: \"06:00\"", "close: \"08:44\"")).isOpen(kst("2026-10-28T08:50:00")));
    }
}
