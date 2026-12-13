"""승인 없이는 실행되지 않는다(카드 Day 15 L74~77·L102·L112). 시험 이름의 card_ 는 카드의 거부 시험 3종이다.

모든 시험은 가짜 kubectl 로 돈다. '실행됐다'는 쓰기 runner 가 불렸다는 뜻이다(write.calls).
"""

from __future__ import annotations

import dataclasses
import json

import pytest
from actions_support import SLACK, World, closed_market

from ops_agent.actions import audit as audit_mod
from ops_agent.actions.approvals import Grant, GrantError, grant
from ops_agent.actions.service import Approver

OPERATOR = "--as=system:serviceaccount:margin-watch:ops-agent-operator"


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_approved_risk_restart_runs_once_as_the_operator_and_is_verified(world):
    request = world.propose()
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert outcome.status == "verified"
    assert len(world.write.calls) == 1
    argv = world.write.calls[0]
    assert OPERATOR in argv and argv[argv.index(OPERATOR) + 2:][:3] == ["patch", "deployment", "risk"]
    assert "--dry-run=server" not in argv
    body = json.loads(argv[argv.index("-p") + 1])
    assert body["spec"]["template"]["metadata"]["annotations"]["margin-watch/action-request"] == request.id
    assert world.events(request.id) == ["requested", "posted", "approved", "executing", "executed", "verified"]
    assert audit_mod.check_approvals(world.audit.lines()) == []
    assert "감사 #" in world.updates[-1][1]


# ---- 카드의 거부 시험 3종 ----
def test_card_execution_without_an_approval_record_is_impossible(world):
    request = world.propose()
    # 승인 레코드는 모듈 밖에서 만들 수 없다
    with pytest.raises(TypeError):
        Grant(request=request, approval_seq=1, approval_hash="0" * 64, actor="x")
    # 승인 줄이 아닌 감사 줄로는 만들 수 없다
    with pytest.raises(GrantError):
        grant(request, world.audit.lines()[-1])
    # Grant 가 아닌 것을 넘기면 거절하고 kubectl 을 부르지 않는다
    for fake in (None, "approved", {"request": request.to_dict()}, request):
        assert world.executor.execute(fake).status == "denied"  # type: ignore[arg-type]
    assert world.write.calls == []
    assert "executing" not in world.events()


def test_card_expired_request_is_refused(world):
    request = world.propose()
    world.clock.advance(world.cfg.expiry_seconds)  # 정확히 10분: 만료
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert (outcome.status, outcome.reason) == ("denied", "expired")
    assert world.write.calls == []
    assert world.events(request.id)[-1] == "denied"


def test_card_kill_switch_refuses_execution(world):
    request = world.propose()
    world.store.engage_kill("drill", "cli:fake-user", world.clock())  # CLI 'stop' 이 파일부터 만든 순간
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert (outcome.status, outcome.reason) == ("denied", "kill_switch")
    assert world.write.calls == []


# ---- 위조·재사용 ----
def test_a_grant_moved_to_another_request_is_refused(world):
    first, second = world.propose(), world.propose("restart", "collector")
    approved = world.audit.append("approved", actor="slack:x", request_id=first.id, request_hash=first.hash)
    forged = dataclasses.replace(grant(first, approved), request=second)  # 다른 요청으로 바꿔 끼움
    assert world.executor.execute(forged).reason == "approval_not_in_audit"
    assert world.write.calls == []


def test_request_changed_after_approval_is_refused(world):
    request = world.propose()
    approved = world.audit.append("approved", actor="slack:x", request_id=request.id, request_hash=request.hash)
    the_grant = grant(request, approved)
    world.store.save(dataclasses.replace(request, target="collector"))  # 승인 뒤 파일을 고침
    assert world.executor.execute(the_grant).reason == "hash_mismatch"
    assert world.write.calls == []


def test_the_same_grant_cannot_run_twice(world):
    request = world.propose()
    approved = world.audit.append("approved", actor="slack:x", request_id=request.id, request_hash=request.hash)
    the_grant = grant(request, approved)
    assert world.executor.execute(the_grant).status == "verified"
    assert world.executor.execute(the_grant).reason == "already_used"
    assert len(world.write.calls) == 1


def test_second_click_on_an_approved_request_is_refused(world):
    request = world.propose()
    world.daemon.approve(request.id, world.slack_click(request.id))
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert (outcome.status, outcome.reason) == ("denied", "already_used")
    assert len(world.write.calls) == 1


def test_a_hand_written_approval_line_outside_the_daemon_breaks_the_chain(world):
    request = world.propose()
    path = next(world.store.audit_dir.glob("audit-*.jsonl"))
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps({"seq": 99, "event": "approved", "request_id": request.id}) + "\n")
    outcome = world.daemon.executor.execute(grant(request, {
        "event": "approved", "request_id": request.id, "seq": 99, "hash": "f" * 64,
        "detail": {"request_hash": request.hash}}))
    assert outcome.reason == "audit_unreadable"
    assert world.write.calls == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"user": "UFAKE99999"}, "not_approver"),
        ({"channel": "CFAKE99999"}, "wrong_channel"),
        ({"bot_id": "BFAKE99999"}, "wrong_message"),  # 다른 봇이 올린 메시지
        ({"message_ts": "1765500000.999999"}, "wrong_message"),  # 가짜 메시지의 버튼
    ],
)
def test_only_the_approver_in_the_approvals_channel_on_the_posted_message_counts(world, change, reason):
    request = world.propose()
    outcome = world.daemon.approve(request.id, world.slack_click(request.id, **change))
    assert (outcome.status, outcome.reason) == ("denied", reason)
    assert world.write.calls == []
    # 거절된 클릭 뒤에도 진짜 승인자는 아직 승인할 수 있다
    assert world.daemon.approve(request.id, world.slack_click(request.id)).status == "verified"


def test_cli_approval_must_come_from_the_daemon_user(world):
    request = world.propose()
    assert world.daemon.approve(request.id, Approver("cli", "someone-else")).reason == "not_approver"
    assert world.daemon.approve(request.id, world.cli()).status == "verified"


def test_unknown_request_is_refused_without_writing_its_id(world):
    outcome = world.daemon.approve("../../x", world.cli())
    assert outcome.reason == "unknown_request"
    assert world.audit.lines()[-1]["request_id"] is None


# ---- 시험 요청과 실패 ----
def test_drill_request_runs_only_as_a_server_dry_run(world):
    request = world.propose(drill=True)
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert outcome.status == "executed_dry_run"
    assert world.write.calls[0][-1] == "--dry-run=server"
    assert world.read.calls == []  # dry-run 은 사후 확인을 하지 않는다


def test_kubectl_failure_is_recorded_and_not_retried(tmp_path):
    world = World(tmp_path)
    world.write.result = (1, b"", b"Error from server (Forbidden): token=FAKETOKEN01")
    request = world.propose()
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert outcome.status == "failed"
    assert "FAKETOKEN01" not in outcome.reason
    assert len(world.write.calls) == 1
    assert world.events(request.id)[-1] == "failed"


def test_rollout_that_never_finishes_ends_in_verify_timeout(tmp_path):
    from actions_support import deployment

    world = World(tmp_path)
    world.read.result = (0, deployment(done=False), b"")
    world.executor.sleep = lambda seconds: world.clock.advance(seconds)
    request = world.propose()
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert outcome.status == "verify_timeout"


def test_guard_refusal_does_not_call_kubectl(tmp_path):
    world = World(tmp_path)
    world.facts_value = closed_market(world.clock(), session_open=True, last_trade_age_seconds=5.0)
    request = world.propose("restart", "collector")
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert outcome.reason == "guard:collector_receiving"
    assert world.write.calls == []


def test_check_approvals_finds_execution_without_approval(world):
    request = world.propose()
    world.audit.append("executing", actor="executor", request_id=request.id, request_hash=request.hash,
                       expires_at=request.expires_at)
    problems = audit_mod.check_approvals(world.audit.lines())
    assert problems and "no approval" in problems[0]


def test_slack_identity_in_tests_is_synthetic():
    assert all("FAKE" in value for value in (SLACK.member_id, SLACK.channel, SLACK.bot_id))


# 승인 뒤 실행 직전에 바뀐 경우: 실행기 자신이 다시 본다(서비스 확인만 믿지 않는다)
def _granted(world):  # noqa: ANN001, ANN202
    request = world.propose()
    approved = world.audit.append("approved", actor="slack:x", request_id=request.id, request_hash=request.hash)
    return grant(request, approved)


def test_card_executor_itself_refuses_after_expiry(world):
    the_grant = _granted(world)
    world.clock.advance(world.cfg.expiry_seconds + 1)
    assert world.executor.execute(the_grant).reason == "expired"
    assert world.write.calls == []


def test_card_executor_itself_refuses_under_kill_switch(world):
    the_grant = _granted(world)
    world.store.engage_kill("drill", "cli:fake-user", world.clock())
    assert world.executor.execute(the_grant).reason == "kill_switch"
    assert world.write.calls == []


def test_refused_click_is_recorded_but_does_not_close_the_request(world):
    request = world.propose()
    world.daemon.approve(request.id, world.slack_click(request.id, user="UFAKE99999"))
    assert world.events(request.id)[-1] == "approval_refused"
    assert world.daemon.reject(request.id, world.slack_click(request.id)).status == "rejected"
