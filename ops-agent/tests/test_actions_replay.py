"""연습 구역(margin-watch-replay)에서 승인한 조치를 실제로 실행하기(2026-12-19). 값은 모두 합성이다.

지키려는 것: 연습 요청은 실데이터에 닿지 않고, 실데이터 요청은 연습 구역에 닿지 않는다.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from actions_support import SLACK, World, closed_market, config, deployment

from ops_agent.actions import cli, facts, guards, slack_app
from ops_agent.actions import audit as audit_mod
from ops_agent.actions.model import ProposalError, Request, build_request
from ops_agent.actions.store import Store

START = {"action": "start", "target": "collector", "why": "합성"}


def _down(world: World) -> None:
    world.facts_value = closed_market(world.clock(), collector_replicas=0)


def test_approved_drill_request_really_runs_only_in_the_drill_zone(tmp_path):
    world = World(tmp_path)
    _down(world)
    request = world.propose("start", "collector", env="replay")
    assert world.write.calls == []  # 승인 전에는 아무것도 하지 않는다
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert outcome.status == "verified"
    assert len(world.write.calls) == 1
    assert world.write.calls[0][3:] == ["--as=system:serviceaccount:margin-watch-replay:ops-agent-operator", "--request-timeout=20s",
                                        "scale", "deployment/collector", "--replicas=1", "-n", "margin-watch-replay"]
    assert all(call[call.index("-n") + 1] == "margin-watch-replay" for call in world.read.calls)  # 사후 확인도 연습 구역
    assert set(world.facts_envs) == {"replay"}
    line = next(x for x in world.audit.lines() if x["event"] == "executing")
    assert line["detail"]["env"] == "replay" and line["detail"]["dry_run"] is False
    assert audit_mod.check_approvals(world.audit.lines()) == []


def test_real_request_never_touches_the_drill_zone(tmp_path):
    world = World(tmp_path)
    request = world.propose("restart", "risk")
    world.daemon.approve(request.id, world.slack_click(request.id))
    assert "margin-watch-replay" not in json.dumps(world.write.calls + world.read.calls)
    assert set(world.facts_envs) == {"real"}


def test_ai_cannot_make_a_drill_zone_request(tmp_path):
    """U6: 응답기는 연습 제안을 실행기에 넘기지 않는다. 넘겨도 받지 않는다."""
    with pytest.raises(ProposalError, match="only from a person"):
        build_request({**START, "alerts": ["CollectorNoTradeInSession"]}, origin="ai:x",
                      now=datetime(2026, 12, 19, tzinfo=timezone.utc), expiry_seconds=600, env="replay")
    world = World(tmp_path)
    world.store.put("replay_proposal", {"origin": "ai:x", "proposal": {**START, "alerts": ["CollectorNoTradeInSession"]}}, world.clock())
    world.daemon.process_inbox()
    assert world.store.ids() == [] and world.events()[-1] == "proposal_dropped"


def test_the_zone_comes_from_the_inbox_kind_not_from_the_proposal(tmp_path):
    """제안 내용에 구역을 적어도 소용없다. 종류 이름이 달라서, 구역을 모르는 옛 실행기는 연습 요청을 버린다(실데이터로 만들지 않는다)."""
    world = World(tmp_path)
    world.store.put("proposal", {"origin": "cli:x", "proposal": {**START, "env": "replay"}}, world.clock())
    world.daemon.process_inbox()
    assert world.store.load(world.store.ids()[0])[0].env == "real"
    store = Store(tmp_path / "cli")
    assert cli.main(["--data-dir", str(store.data_dir), "propose", "start", "collector", "--reason", "x", "--replay"]) == 0
    assert [item["kind"] for _, item in store.take()] == ["replay_proposal"]


def test_changing_the_zone_after_approval_is_refused(tmp_path):
    world = World(tmp_path)
    _down(world)
    request = world.propose("start", "collector", env="replay")
    path = world.store.requests / f"{request.id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    original = world.daemon.notifier.update_request

    def tamper(req, message, text):  # 승인 줄이 쓰인 뒤, 실행 전에 구역을 실데이터로 바꿔 본다
        del data["request"]["env"]
        path.write_text(json.dumps(data), encoding="utf-8")
        world.daemon.notifier.update_request = original

    world.daemon.notifier.update_request = tamper
    outcome = world.daemon.approve(request.id, world.slack_click(request.id))
    assert (outcome.status, outcome.reason) == ("denied", "hash_mismatch")
    assert world.write.calls == []


def test_old_requests_keep_their_fingerprint():
    old = {"id": "a1b2c3d4", "action": "restart", "target": "risk", "origin": "cli:x", "alerts": [], "drill": False, "why": "합성",
           "created_at": "2026-12-15T00:00:00Z", "expires_at": "2026-12-15T00:10:00Z"}
    request = Request.from_dict(old)
    assert request.env == "real" and request.to_dict() == old
    assert Request.from_dict({**old, "env": "replay"}).hash != request.hash
    with pytest.raises(ProposalError):
        Request.from_dict({**old, "env": "monitoring"})


def test_daily_counts_are_separate_and_kis_guards_are_real_only():
    monday_1600 = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)  # 평일 16:00 KST: 일봉을 받는 때
    down = closed_market(monday_1600, collector_replicas=0)
    cfg = config(max_per_day=2)

    def done(env, n):
        return [{"event": "executing", "ts": monday_1600.isoformat(),
                 "detail": {"action": "start", "target": "collector", "dry_run": False, "env": env}}] * n

    def check(env, lines):
        return guards.check(build_request(START, origin="cli:x", now=monday_1600, expiry_seconds=600, env=env), monday_1600, down, lines, cfg)

    assert check("real", []) == "guard:quiet_window"
    assert check("replay", done("replay", 1)) is None       # KIS 접근 토큰이 없으니 하루 1회 제한을 걸지 않는다
    assert check("replay", done("replay", 2)) == "guard:daily_cap"
    assert check("replay", done("real", 5)) is None
    assert check("real", done("replay", 5)) == "guard:quiet_window"  # 연습이 실데이터 횟수를 쓰지 않는다


def test_start_is_refused_when_the_drill_collector_is_already_up(tmp_path):
    world = World(tmp_path)
    request = world.propose("start", "collector", env="replay")
    assert world.daemon.approve(request.id, world.slack_click(request.id)).reason == "guard:not_stopped"
    assert world.write.calls == []


def test_facts_ask_only_about_the_requested_zone():
    now = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)
    for env, mine, alert in (("real", "margin-watch", "PodRestartingRepeatedly"),
                             ("replay", "margin-watch-replay", "ReplayPodRestartingRepeatedly")):
        calls: list[list[str]] = []

        def runner(argv, timeout, calls=calls, alert=alert):
            calls.append(argv)
            body = [{"labels": {"alertname": alert, "container": "collector"}, "status": {"state": "active"}, "fingerprint": "f",
                     "startsAt": "2026-12-14T00:50:00Z"}] if "alerts?" in argv[-1] else {"status": "success", "data": {"result": []}}
            return 0, deployment() if "deployments" in argv else json.dumps(body).encode(), b""

        got = facts.read_facts(now, env, runner=runner)
        assert got.collector_restart_alert is True
        queries = [c[-1] for c in calls if "query_range" in c[-1]]
        assert len(queries) == 4 and all(f"namespace%3D%22{mine}%22" in q for q in queries)
        assert {c[c.index("-n") + 1] for c in calls if "-n" in c} == {mine}


def test_slack_message_says_drill_zone_first(tmp_path):
    world = World(tmp_path)
    _down(world)
    request = world.propose("start", "collector", env="replay")
    blocks = slack_app.request_blocks(request, world.facts_value, "합성 메모")
    text = blocks[0]["text"]["text"]
    assert text.startswith("*[조치 요청] [연습용] collector 되살림")
    assert "연습 구역에서만" in blocks[1]["elements"][0]["confirm"]["text"]["text"]
    assert SLACK.channel not in text


def test_notifier_gets_the_drill_note_instead_of_the_token_hint(tmp_path):
    world = World(tmp_path)
    _down(world)
    notes = []
    world.daemon.notifier.post_request = lambda request, facts_, note: notes.append(note)
    world.propose("start", "collector", env="replay")
    assert "실제 수집기는 바뀌지 않는다" in notes[0] and "토큰" not in notes[0]
