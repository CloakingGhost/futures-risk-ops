"""응답기 폴링·묶기·상태. 알람 JSON 은 손으로 만든 합성값이다."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ops_agent import kube
from ops_agent.responder import batch, poll
from ops_agent.responder.state import State, append_run

TARGETS = ("CollectorNoTradeInSession", "DbConnectionsHigh", "PodRestartingRepeatedly")
T0 = datetime(2026, 12, 5, 7, 10, 0, tzinfo=timezone.utc)  # 16:10 KST


def am_alert(name: str, starts: str = "2026-12-05T07:10:03.123456789Z", fp: str = "fp1", state: str = "active", **labels):
    return {
        "labels": {"alertname": name, "severity": "critical", **labels},
        "annotations": {"summary": f"[합성] {name}", "description": "합성"},
        "fingerprint": fp,
        "startsAt": starts,
        "status": {"state": state, "silencedBy": [], "inhibitedBy": []},
    }


def alert(name: str = "CollectorNoTradeInSession", seconds: int = 0, fp: str = "fp1", **labels) -> poll.Alert:
    return poll.Alert(name=name, fingerprint=fp, starts_at=T0 + timedelta(seconds=seconds), labels={"alertname": name, **labels})


# ---- 폴링 ------------------------------------------------------------------------------------------


def test_only_target_alerts_that_are_active_are_kept_in_start_order():
    body = json.dumps(
        [
            am_alert("Watchdog", fp="w"),  # 스택 기본 알람: 늘 울린다
            am_alert("DbConnectionsHigh", "2026-12-05T07:12:00Z", fp="b"),
            am_alert("CollectorNoTradeInSession", fp="a"),
            am_alert("PodRestartingRepeatedly", fp="c", state="suppressed"),
        ]
    )
    alerts = poll.parse_alerts(body, TARGETS)
    assert [a.name for a in alerts] == ["CollectorNoTradeInSession", "DbConnectionsHigh"]
    assert alerts[0].starts_at == datetime(2026, 12, 5, 7, 10, 3, 123456, tzinfo=timezone.utc)
    assert alerts[0].summary == "[합성] CollectorNoTradeInSession"


def test_same_occurrence_has_the_same_key_and_a_new_start_is_a_new_occurrence():
    first = poll.parse_alerts(json.dumps([am_alert("DbConnectionsHigh")]), TARGETS)[0]
    again = poll.parse_alerts(json.dumps([am_alert("DbConnectionsHigh")]), TARGETS)[0]
    later = poll.parse_alerts(json.dumps([am_alert("DbConnectionsHigh", "2026-12-05T09:00:00Z")]), TARGETS)[0]
    assert first.key == again.key != later.key


def test_drill_label_marks_a_test_alert():
    drill = poll.parse_alerts(json.dumps([am_alert("DbConnectionsHigh", job="drill")]), TARGETS)[0]
    assert drill.drill and not alert().drill


def test_an_alert_with_an_unreadable_start_is_skipped_not_fatal():
    body = json.dumps([am_alert("DbConnectionsHigh", "yesterday", fp="x"), am_alert("CollectorNoTradeInSession")])
    assert [a.name for a in poll.parse_alerts(body, TARGETS)] == ["CollectorNoTradeInSession"]


@pytest.mark.parametrize("body", ["not json", '{"alerts": []}'])
def test_unexpected_answer_is_a_poll_error(body):
    with pytest.raises(poll.PollError):
        poll.parse_alerts(body, TARGETS)


def test_long_label_and_annotation_text_is_cut():
    item = am_alert("DbConnectionsHigh")
    item["annotations"]["summary"] = "x" * 5000
    assert len(poll.parse_alerts(json.dumps([item]), TARGETS)[0].summary) == poll.MAX_TEXT


def test_fetch_reads_the_fixed_alertmanager_path_as_the_read_only_account():
    calls = []

    def runner(argv, timeout):
        calls.append(argv)
        return 0, json.dumps([am_alert("DbConnectionsHigh")]).encode(), b""

    assert [a.name for a in poll.fetch(TARGETS, runner=runner)] == ["DbConnectionsHigh"]
    assert calls == [[*kube.BASE_ARGS, "get", "--raw", kube.ALERTMANAGER_ALERTS]]


def test_fetch_failure_is_a_poll_error():
    def forbidden(argv, timeout):
        return 1, b"", b"Error from server (Forbidden)"

    with pytest.raises(poll.PollError, match="Forbidden"):
        poll.fetch(TARGETS, runner=forbidden)


# ---- 묶기 ------------------------------------------------------------------------------------------


def test_alerts_starting_within_60_seconds_are_one_investigation():
    alerts = [alert(seconds=0, fp="a"), alert("DbConnectionsHigh", seconds=59, fp="b"), alert(seconds=200, fp="c")]
    plans = batch.plan(alerts, T0 + timedelta(minutes=4), batch_seconds=60, late_minutes=30, queue_max=3)
    assert [(p.kind, [a.fingerprint for a in p.alerts]) for p in plans] == [
        ("investigate", ["a", "b"]),
        ("investigate", ["c"]),
    ]


def test_alerts_first_seen_more_than_30_minutes_after_start_are_late():
    alerts = [alert(seconds=0, fp="old"), alert(seconds=1900, fp="new")]
    plans = batch.plan(alerts, T0 + timedelta(seconds=1950), batch_seconds=60, late_minutes=30, queue_max=3)
    assert [(p.kind, [a.fingerprint for a in p.alerts]) for p in plans] == [("late", ["old"]), ("investigate", ["new"])]


def test_one_runs_three_wait_and_the_rest_overflow():
    alerts = [alert(seconds=120 * i, fp=str(i)) for i in range(6)]
    plans = batch.plan(alerts, T0 + timedelta(minutes=11), batch_seconds=60, late_minutes=30, queue_max=3)
    assert [p.kind for p in plans] == ["investigate"] * 4 + ["queue"]
    assert [a.fingerprint for a in plans[-1].alerts] == ["4", "5"]


# ---- 상태 ------------------------------------------------------------------------------------------


def test_hourly_cap_is_four_and_daily_cap_counts_the_kst_date(tmp_path):
    state = State(tmp_path / "state.json")
    for minutes in (0, 10, 20):
        state.add_run(T0 + timedelta(minutes=minutes))
    assert state.cap_reason(T0 + timedelta(minutes=30), 4, 10) is None
    state.add_run(T0 + timedelta(minutes=30))
    assert state.cap_reason(T0 + timedelta(minutes=40), 4, 10) == "hour"
    assert state.cap_reason(T0 + timedelta(minutes=61), 4, 10) is None  # 첫 조사가 1시간 밖으로
    assert state.cap_reason(T0 + timedelta(minutes=61), 4, 4) == "day"
    # 2026-12-05 23:59 KST 와 12-06 00:01 KST 는 다른 날이다
    night = State(None)
    night.add_run(datetime(2026, 12, 5, 14, 59, tzinfo=timezone.utc))
    assert night.cap_reason(datetime(2026, 12, 5, 16, 1, tzinfo=timezone.utc), 9, 1) is None


def test_notice_lines_are_sent_once_an_hour_per_kind():
    state = State(None)
    assert state.take_notice("cap_hour", T0)
    assert not state.take_notice("cap_hour", T0 + timedelta(minutes=59))
    assert state.take_notice("late", T0 + timedelta(minutes=1))
    assert state.take_notice("cap_hour", T0 + timedelta(minutes=61))


def test_state_survives_a_restart_and_old_entries_are_pruned(tmp_path):
    path = tmp_path / "sub" / "state.json"
    state = State(path)
    state.mark_seen(["old@x"], T0 - timedelta(days=8))
    state.mark_seen(["new@x"], T0)
    state.add_run(T0)
    state.save()
    again = State(path)
    assert again.is_seen("old@x") and again.is_seen("new@x")
    again.prune(T0)
    assert not again.is_seen("old@x") and again.is_seen("new@x") and len(again.runs) == 1


def test_state_without_a_path_is_never_written(tmp_path):
    state = State(None)
    state.mark_seen(["a"], T0)
    state.save()
    assert list(tmp_path.iterdir()) == []


def test_run_records_go_to_a_monthly_jsonl_file(tmp_path):
    path = append_run(tmp_path, {"status": "ok"}, datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc))  # 2027-01-01 KST
    assert path.name == "runs-2027-01.jsonl"
    assert json.loads(path.read_text(encoding="utf-8").splitlines()[0]) == {"status": "ok"}
