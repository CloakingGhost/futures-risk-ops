"""종료 보고: 조사했던 알람이 모두 풀리면 기록을 모아 한 번 올린다. 값은 모두 합성이다."""

from __future__ import annotations

import json
from datetime import timedelta

from actions_support import START, Clock, World, closed_market

from ops_agent.responder import cli, investigate, poll, schema
from ops_agent.responder.config import load
from ops_agent.responder.state import State
from ops_agent.responder.verify import ToolCall

REPORT = {
    "summary": "합성 요약", "status_now": "ongoing", "origin": "internal",
    "hypotheses": [{"cause": "누군가 <레플리카>를 0 으로 내렸다", "confidence": "높음",
                    "evidence": [{"source": "k8s", "tool": "k8s_get", "args": "", "quote": "replicas: 0", "at": ""}]}],
    "runbook": "CollectorNoTradeInSession", "runbook_step": 4, "not_checked": [],
    "proposed_action": {"action": "none", "hypothesis": 0, "why": ""},
}


def investigator(text, **kwargs):
    outcome = investigate.Outcome(status="ok", calls=[ToolCall("k8s_get", {}, "replicas: 0")])
    outcome.report = schema.Report.model_validate(REPORT)
    return outcome


def make(tmp_path, clock, *, replay=True, audit=None, send_ok=lambda: True, state=None):
    sent: list[str] = []

    def send(text):
        sent.append(text)
        return send_ok()

    responder = cli.Responder(load(), state or State(tmp_path / "state.json"), tmp_path / "data", claude=[], send=send, clock=clock,
                              sleep=clock.advance, investigator=investigator, replay_mode=replay, audit_dir=audit)
    return responder, sent


def alert(fp="fp1", **labels):
    return poll.Alert("CollectorNoTradeInSession", fp, START, labels=labels)


def closings(sent):
    return [text for text in sent if text.startswith("[종료 보고]")]


def test_closing_report_comes_once_after_the_alert_is_gone(tmp_path):
    clock = Clock(START + timedelta(seconds=40))
    responder, sent = make(tmp_path, clock)
    responder.handle([alert()])
    assert len(sent) == 2 and not closings(sent)  # 알람 글, AI 보고
    clock.advance(200)
    responder.handle([alert()])          # 아직 울린다
    clock.advance(15)
    responder.handle([])                 # 처음 안 보인 때
    clock.advance(60)
    responder.handle([])
    assert not closings(sent)            # 75초가 안 됐다
    clock.advance(15)
    responder.handle([])
    clock.advance(300)
    responder.handle([])
    text, = closings(sent)
    assert "알람이 울림" in text and "AI 첫 보고(알람 뒤 40초)" in text and "알람이 풀림(알람 뒤 4분 15초)" in text
    assert "&lt;레플리카&gt;" in text and "조치 4" in text and "0건" in text and "사람이 채울 것" in text
    saved = [json.loads(line) for f in (tmp_path / "data").glob("closed-*.jsonl") for line in f.read_text(encoding="utf-8").splitlines()]
    assert len(saved) == 1 and saved[0]["message"] == text and saved[0]["target"] == "replay"


def test_flapping_alert_restarts_the_wait(tmp_path):
    clock = Clock(START + timedelta(seconds=40))
    responder, sent = make(tmp_path, clock)
    responder.handle([alert()])
    for firing in ([], [alert()], []):    # 잠깐 안 보였다가 다시 보임(Alertmanager 가 다시 뜬 때)
        clock.advance(60)
        responder.handle(firing)
    assert not closings(sent)


def test_waits_for_every_alert_of_the_incident(tmp_path):
    clock = Clock(START + timedelta(seconds=40))
    responder, sent = make(tmp_path, clock)
    responder.handle([alert("fp1"), alert("fp2")])
    for _ in range(3):
        clock.advance(80)
        responder.handle([alert("fp2")])
    assert not closings(sent)


def test_restart_of_the_responder_and_send_failure_do_not_lose_the_report(tmp_path):
    clock = Clock(START + timedelta(seconds=40))
    responder, _ = make(tmp_path, clock)
    responder.handle([alert()])
    ok = [False, True]
    responder, sent = make(tmp_path, clock, send_ok=lambda: ok.pop(0), state=State(tmp_path / "state.json"))
    for _ in range(4):
        clock.advance(80)
        responder.handle([])
    assert len(closings(sent)) == 2 and ok == []  # 한 번 실패, 한 번 성공, 그 뒤로는 없음
    assert State(tmp_path / "state.json").open == []  # 다시 켜도 또 올리지 않는다


def test_report_shows_only_approved_actions_of_the_same_zone(tmp_path):
    world = World(tmp_path / "w")
    world.clock.now = START + timedelta(seconds=100)
    world.facts_value = closed_market(world.clock(), collector_replicas=0)
    drill = world.propose("start", "collector", env="replay")
    world.daemon.approve(drill.id, world.cli())
    real = world.propose("restart", "risk")
    world.daemon.approve(real.id, world.cli())
    dry = world.propose("start", "collector", env="replay", drill=True)
    world.daemon.approve(dry.id, world.cli())
    for replay, mine, other in ((True, drill.id, real.id), (False, real.id, drill.id)):
        clock = Clock(START + timedelta(seconds=40))
        responder, sent = make(tmp_path / str(replay), clock, replay=replay, audit=world.store.audit_dir)
        responder.handle([alert()])
        for _ in range(3):
            clock.advance(80)
            responder.handle([])
        text, = closings(sent)
        assert "1건" in text and f"`{mine}`" in text and "실행 뒤 정상 확인됨" in text
        assert other not in text and dry.id not in text


def test_broken_audit_lines_do_not_stop_the_report(tmp_path):
    (tmp_path / "audit-2026-12.jsonl").write_text('not json\n[]\n{"ts": "x", "event": "approved"}\n', encoding="utf-8")
    from ops_agent.responder import closing
    assert closing.executions(tmp_path, "real", START, START + timedelta(hours=1)) == []
