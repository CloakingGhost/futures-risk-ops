"""실행 직전 가드(U5 계획 5-6). 시각·지표는 합성값."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from actions_support import World, closed_market, config

from ops_agent.actions import guards
from ops_agent.actions.facts import Facts
from ops_agent.actions.model import build_request

# 2026-12-14(월) 10:00 KST: 주간장 중
MONDAY_10 = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)
SAT_11 = datetime(2026, 12, 12, 2, 0, tzinfo=timezone.utc)


def _request(action: str, target: str, now: datetime, drill: bool = False):  # noqa: ANN202
    return build_request({"action": action, "target": target, "drill": drill}, origin="cli:x", now=now,
                         expiry_seconds=600)


def _executing(ts: datetime, action: str, target: str, dry_run: bool = False) -> dict:
    return {"event": "executing", "ts": ts.isoformat(), "detail": {"action": action, "target": target, "dry_run": dry_run}}


def _open(now: datetime, **changes) -> Facts:  # noqa: ANN003
    return closed_market(now, session_open=True, **changes)


ENABLED = config(collector_actions_enabled=True)


def test_collector_actions_can_be_switched_off():
    # 2026-12-15 사용자 결정으로 기본은 켬. 끄면(false) collector 조치는 모두 거절, risk 재시작은 상관없다
    off = config(collector_actions_enabled=False)
    reason = guards.check(_request("restart", "collector", SAT_11), SAT_11, closed_market(SAT_11), [], off)
    assert reason == "guard:collector_disabled"
    assert guards.check(_request("restart", "risk", SAT_11), SAT_11, closed_market(SAT_11), [], off) is None


def test_risk_restart_daily_cap_and_interval():
    now = SAT_11
    one = [_executing(now - timedelta(minutes=5), "restart", "risk")]
    assert guards.check(_request("restart", "risk", now), now, closed_market(now), one, ENABLED) == "guard:risk_interval"
    three = [_executing(now - timedelta(hours=h), "restart", "risk") for h in (1, 2, 1.5)]
    assert guards.check(_request("restart", "risk", now), now, closed_market(now), three, ENABLED) == "guard:risk_daily_cap"
    # dry-run 은 세지 않는다
    drills = [_executing(now - timedelta(minutes=1), "restart", "risk", dry_run=True)] * 5
    assert guards.check(_request("restart", "risk", now), now, closed_market(now), drills, ENABLED) is None


def test_total_daily_cap_counts_by_kst_date():
    now = SAT_11
    yesterday = [_executing(now - timedelta(days=1), "restart", "risk")] * 9
    assert guards.check(_request("restart", "risk", now), now, closed_market(now), yesterday, ENABLED) is None
    cfg = config(collector_actions_enabled=True, max_per_day=1, risk_restart_interval_minutes=1)
    today = [_executing(now - timedelta(minutes=30), "restart", "risk")]
    assert guards.check(_request("restart", "risk", now), now, closed_market(now), today, cfg) == "guard:daily_cap"


def test_collector_restart_while_trades_arrive_is_refused():
    facts = _open(MONDAY_10, last_trade_age_seconds=3.0, not_subscribed_seconds=0.0)
    assert guards.check(_request("restart", "collector", MONDAY_10), MONDAY_10, facts, [], ENABLED) == \
        "guard:collector_receiving"


@pytest.mark.parametrize("changes", [{"last_trade_age_seconds": 601.0}, {"not_subscribed_seconds": 301.0}])
def test_collector_restart_in_session_is_allowed_once_collection_has_stopped(changes):
    facts = _open(MONDAY_10, **{"last_trade_age_seconds": 5.0, "not_subscribed_seconds": 0.0, **changes})
    assert guards.check(_request("restart", "collector", MONDAY_10), MONDAY_10, facts, [], ENABLED) is None


def test_unknown_facts_refuse_collector_actions():
    facts = _open(MONDAY_10, last_trade_age_seconds=None, not_subscribed_seconds=None)
    assert guards.check(_request("restart", "collector", MONDAY_10), MONDAY_10, facts, [], ENABLED) == \
        "guard:facts_unavailable"
    unknown = Facts(read_at=MONDAY_10)
    assert guards.check(_request("stop", "collector", MONDAY_10), MONDAY_10, unknown, [], ENABLED) == \
        "guard:facts_unavailable"


def test_closing_auction_and_daily_bar_window_refuse_collector_actions():
    facts = _open(MONDAY_10, closing_auction=True, last_trade_age_seconds=700.0)
    assert guards.check(_request("restart", "collector", MONDAY_10), MONDAY_10, facts, [], ENABLED) == \
        "guard:closing_auction"
    at_1600 = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)  # 16:00 KST 월요일
    assert guards.check(_request("restart", "collector", at_1600), at_1600, closed_market(at_1600), [], ENABLED) == \
        "guard:quiet_window"
    sat_1600 = datetime(2026, 12, 12, 7, 0, tzinfo=timezone.utc)  # 주말은 막지 않는다
    assert guards.check(_request("restart", "collector", sat_1600), sat_1600, closed_market(sat_1600), [], ENABLED) is None


def test_collector_start_budget_is_one_per_day_but_stop_is_not_limited():
    now = SAT_11
    used = [_executing(now - timedelta(hours=1), "restart", "collector")]
    assert guards.check(_request("restart", "collector", now), now, closed_market(now), used, ENABLED) == \
        "guard:collector_daily_start"
    stopped = closed_market(now, collector_replicas=0)
    assert guards.check(_request("start", "collector", now), now, stopped, used, ENABLED) == \
        "guard:collector_daily_start"
    stops = [_executing(now - timedelta(hours=h), "stop", "collector") for h in (1, 2)]
    assert guards.check(_request("stop", "collector", now), now, closed_market(now), used + stops, ENABLED) is None


def test_stop_in_session_needs_the_restart_alert_and_start_needs_zero_replicas():
    facts = _open(MONDAY_10, collector_restart_alert=False)
    assert guards.check(_request("stop", "collector", MONDAY_10), MONDAY_10, facts, [], ENABLED) == \
        "guard:collector_not_restarting"
    firing = _open(MONDAY_10, collector_restart_alert=True)
    assert guards.check(_request("stop", "collector", MONDAY_10), MONDAY_10, firing, [], ENABLED) is None
    assert guards.check(_request("start", "collector", SAT_11), SAT_11, closed_market(SAT_11), [], ENABLED) == \
        "guard:not_stopped"
    assert guards.check(_request("stop", "collector", SAT_11), SAT_11, closed_market(SAT_11, collector_replicas=0), [],
                        ENABLED) == "guard:already_stopped"


def test_token_hint_uses_the_six_hour_rule():
    now = SAT_11
    assert "발급 예상" in guards.token_hint(closed_market(now, collector_started_at=now - timedelta(hours=7)), now)
    assert "같은 토큰" in guards.token_hint(closed_market(now, collector_started_at=now - timedelta(hours=2)), now)
    assert "모름" in guards.token_hint(closed_market(now, collector_started_at=None), now)


def test_guard_runs_in_the_executor_with_the_audit_history(tmp_path):
    world = World(tmp_path)
    first = world.propose()
    assert world.daemon.approve(first.id, world.slack_click(first.id)).status == "verified"
    second = world.propose()
    outcome = world.daemon.approve(second.id, world.slack_click(second.id))
    assert outcome.reason == "guard:risk_interval"


def test_stop_in_session_is_refused_while_the_collector_receives_again():
    """2026-12-18 Q5: 알람 ⑦ 은 마지막 재시작 뒤 30분 울린다. 다시 떠서 받고 있으면(F1) 멈추지 않는다."""
    receiving = _open(MONDAY_10, collector_restart_alert=True, last_trade_age_seconds=30.0)
    assert guards.check(_request("stop", "collector", MONDAY_10), MONDAY_10, receiving, [], ENABLED) == \
        "guard:collector_receiving"
    edge = _open(MONDAY_10, collector_restart_alert=True, last_trade_age_seconds=guards.STOP_RECEIVING_SECONDS - 0.1)
    assert guards.check(_request("stop", "collector", MONDAY_10), MONDAY_10, edge, [], ENABLED) == \
        "guard:collector_receiving"
    crashing = _open(MONDAY_10, collector_restart_alert=True, last_trade_age_seconds=guards.STOP_RECEIVING_SECONDS)
    assert guards.check(_request("stop", "collector", MONDAY_10), MONDAY_10, crashing, [], ENABLED) is None
    unknown = _open(MONDAY_10, collector_restart_alert=True, last_trade_age_seconds=None)
    assert guards.check(_request("stop", "collector", MONDAY_10), MONDAY_10, unknown, [], ENABLED) == \
        "guard:facts_unavailable"
    # 장 밖에서는 체결이 없으니 따지지 않는다(지금처럼)
    assert guards.check(_request("stop", "collector", SAT_11), SAT_11,
                        closed_market(SAT_11, last_trade_age_seconds=5.0), [], ENABLED) is None


def test_collector_start_does_not_need_collector_metrics():
    # collector 가 0대면 세션·종가 단일가 지표가 없다(None). 파드 수만 알면 되살릴 수 있다
    down = Facts(read_at=MONDAY_10, collector_replicas=0)
    assert guards.check(_request("start", "collector", MONDAY_10), MONDAY_10, down, [], ENABLED) is None
    unknown = Facts(read_at=MONDAY_10)
    assert guards.check(_request("start", "collector", MONDAY_10), MONDAY_10, unknown, [], ENABLED) == \
        "guard:facts_unavailable"
    running = Facts(read_at=MONDAY_10, collector_replicas=1)
    assert guards.check(_request("start", "collector", MONDAY_10), MONDAY_10, running, [], ENABLED) == \
        "guard:not_stopped"
    # 다른 collector 조치는 여전히 지표를 요구한다
    assert guards.check(_request("restart", "collector", MONDAY_10), MONDAY_10, down, [], ENABLED) == \
        "guard:facts_unavailable"
