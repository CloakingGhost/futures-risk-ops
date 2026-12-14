"""실행기 본체: 제안 거르기, 만료 청소, 긴급 중단·재개, 받은편지함. 값은 합성."""

from __future__ import annotations

import pytest
from actions_support import World

from ops_agent.actions.service import Approver, LogNotifier
from ops_agent.actions.store import state_of


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.mark.parametrize(
    ("alerts", "action", "target", "kept"),
    [
        (["DbConnectionsHigh"], "restart", "risk", True),
        (["CollectorNoTradeInSession"], "restart", "collector", True),
        (["PodRestartingRepeatedly"], "stop", "collector", True),
        (["DbConnectionsHigh"], "restart", "collector", False),  # 대응표 밖
        (["NodeDiskUsageHigh"], "restart", "risk", False),
        ([], "restart", "risk", False),  # AI 제안인데 알람이 없음
        (["DbConnectionsHigh"], "delete", "postgres", False),  # 허용 표 밖
        (["DbConnectionsHigh"], "rollback", "risk", False),  # 롤백은 문장으로만
    ],
)
def test_ai_proposals_must_match_the_runbook_action_for_the_alert(world, alerts, action, target, kept):
    request = world.propose(action, target, origin="ai:run-1", alerts=alerts)
    assert (request is not None) == kept
    if not kept:
        assert world.events()[-1] == "proposal_dropped"
        assert world.posted == []


def test_proposal_is_posted_and_recorded_with_its_message(world):
    request = world.propose()
    assert world.posted == [request.id]
    _, message = world.store.load(request.id)
    assert message and message["ts"]
    assert world.events(request.id) == ["requested", "posted"]


def test_proposals_are_dropped_while_the_kill_switch_is_on(world):
    world.daemon.stop(world.cli(), "synthetic stop")
    assert world.propose() is None
    assert world.events()[-1] == "proposal_dropped"


def test_sweep_expires_pending_requests_once(world):
    request = world.propose()
    world.clock.advance(599)
    assert world.daemon.sweep() == 0
    world.clock.advance(1)
    assert world.daemon.sweep() == 1
    assert world.daemon.sweep() == 0
    assert world.events(request.id)[-1] == "expired"
    assert "만료" in world.updates[-1][1]
    # 만료 뒤의 승인은 거절, 끝 상태는 그대로
    assert world.daemon.approve(request.id, world.slack_click(request.id)).reason == "already_used"
    assert world.events(request.id)[-1] == "approval_refused"
    assert state_of(world.audit.lines(), request.id) == "expired"


def test_reject_closes_the_request(world):
    request = world.propose()
    assert world.daemon.reject(request.id, world.slack_click(request.id)).status == "rejected"
    assert world.daemon.approve(request.id, world.slack_click(request.id)).reason == "already_used"
    assert world.write.calls == []
    assert state_of(world.audit.lines(), request.id) == "rejected"


def test_repeated_approve_clicks_run_once_and_keep_the_final_state(world):
    # 2026-12-14 U5 S7: 승인을 3번 눌렀더니 실행은 1번이었지만 늦은 클릭의 'denied' 가 끝 상태를 덮어썼다
    request = world.propose(drill=True)
    assert world.daemon.approve(request.id, world.slack_click(request.id)).status == "executed_dry_run"
    for _ in range(2):
        assert world.daemon.approve(request.id, world.slack_click(request.id)).reason == "already_used"
    assert len(world.write.calls) == 1
    assert state_of(world.audit.lines(), request.id) == "executed_dry_run"
    assert world.events(request.id)[-2:] == ["approval_refused", "approval_refused"]
    assert "denied" not in world.events(request.id)


def test_approve_closes_the_buttons_before_running(world):
    request = world.propose(drill=True)
    world.daemon.approve(request.id, world.slack_click(request.id))
    texts = [text for rid, text in world.updates if rid == request.id]
    assert texts[0].startswith("승인됨") and "실행 중" in texts[0]
    assert texts[-1].startswith("시험: 서버 dry-run")


def test_log_lines_stay_english_when_slack_is_off(caplog):
    caplog.set_level("INFO", logger="ops_agent.actions")
    request = type("R", (), {"id": "0123abcd"})()
    LogNotifier().update_request(request, None, "만료됨 · 감사 #1 abc")
    assert caplog.records and all(record.getMessage().isascii() for record in caplog.records)


def test_stop_cancels_pending_requests_and_only_the_cli_can_resume(world):
    first, second = world.propose(), world.propose("restart", "collector")
    world.daemon.stop(world.slack_click(first.id), "pressed in slack")
    assert world.store.kill_engaged()
    assert world.events(first.id)[-1] == "cancelled" and world.events(second.id)[-1] == "cancelled"
    assert world.daemon.resume(world.slack_click(first.id)) is False  # Slack 으로는 재개 못 함
    assert world.store.kill_engaged()
    assert world.daemon.resume(world.cli()) is True
    assert not world.store.kill_engaged()
    assert world.events()[-1] == "kill_switch_off"


def test_stop_from_someone_else_in_slack_is_refused(world):
    world.daemon.stop(Approver("slack", "UFAKE99999"), "not the owner")
    assert not world.store.kill_engaged()


def test_inbox_items_are_processed_in_order_and_removed(world):
    now = world.clock()
    world.store.put("proposal", {"origin": "cli:fake-user", "proposal": {"action": "restart", "target": "risk"}}, now)
    world.clock.advance(1)
    world.daemon.process_inbox()
    request_id = world.store.ids()[0]
    world.store.put("approve", {"user": "fake-user", "request_id": request_id}, world.clock())
    (world.store.inbox / "zzz-broken.json").write_text("{not json", encoding="utf-8")
    world.store.put("mystery", {"user": "fake-user"}, world.clock())
    world.store.put("proposal", {"origin": "slack:x", "proposal": {"action": "restart", "target": "risk"}}, world.clock())
    world.daemon.process_inbox()
    assert list(world.store.inbox.glob("*.json")) == []
    assert world.events(request_id)[-1] == "verified"
    reasons = [line["detail"].get("reason") for line in world.audit.lines() if line["event"] == "proposal_dropped"]
    assert {"unreadable_inbox_file", "unknown_inbox_kind", "bad_origin"} <= set(reasons)


def test_ai_request_id_from_the_responder_is_kept_and_duplicates_are_dropped(world):
    proposal = {"action": "restart", "target": "risk", "alerts": ["DbConnectionsHigh"], "request_id": "a1b2c3d4"}
    assert world.daemon.propose(proposal, "ai:run-1").id == "a1b2c3d4"
    assert world.daemon.propose(proposal, "ai:run-1") is None
    assert world.audit.lines()[-1]["detail"]["reason"] == "duplicate_id"
