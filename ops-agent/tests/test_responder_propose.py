"""응답기의 제안 조치(U5): 거르기, 받은편지함 파일, 보고 줄, 실행기까지 이어지는지. 값은 합성이다."""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from actions_support import World

from ops_agent.actions.store import Store
from ops_agent.responder import investigate, propose, prompt, schema, slack
from ops_agent.responder.poll import Alert
from ops_agent.responder.verify import ToolCall, verify

PROM = '{"status":"subscribed_but_silent","received_volume":0}'
BASE = {
    "summary": "합성 요약",
    "status_now": "ongoing",
    "hypotheses": [
        {"cause": "합성 원인 1", "confidence": "보통",
         "evidence": [{"source": "metric", "tool": "prom_query", "args": "", "quote": "subscribed_but_silent", "at": ""}]},
        {"cause": "합성 원인 2(근거 없음)", "confidence": "낮음",
         "evidence": [{"source": "log", "tool": "loki_search", "args": "", "quote": "결과에 없는 글자", "at": ""}]},
    ],
    "runbook": "CollectorNoTradeInSession",
    "not_checked": [],
}
CALLS = [ToolCall("prom_query", {}, PROM)]


def _checked(action: str, hypothesis: int = 1, why: str = "합성 근거", alerts=("CollectorNoTradeInSession",)):  # noqa: ANN001, ANN202
    data = copy.deepcopy(BASE)
    data["proposed_action"] = {"action": action, "hypothesis": hypothesis, "why": why}
    return verify(schema.Report.model_validate(data), CALLS, tuple(alerts))


def _alert(name: str = "CollectorNoTradeInSession", **labels: str) -> Alert:
    from actions_support import START

    return Alert(name, "fpFAKE1", START, labels={"alertname": name, **labels})


def test_schema_offers_only_five_choices_and_requires_the_field():
    cli_schema = schema.json_schema(("CollectorNoTradeInSession",))
    assert "proposed_action" in cli_schema["required"]
    assert cli_schema["properties"]["proposed_action"]["properties"]["action"]["enum"] == [
        "none", "restart_risk", "restart_collector", "stop_collector", "start_collector"]
    with pytest.raises(ValueError):
        schema.ProposedAction(action="rollback_risk", hypothesis=1, why="")
    # U5 전 형식의 보고도 읽힌다(제안 없음)
    old = {key: value for key, value in BASE.items()}
    assert schema.Report.model_validate(old).proposed_action.action == "none"


def test_prompt_says_a_proposal_is_not_an_execution():
    text = prompt.build((_alert(),), _alert().starts_at, 30)
    assert "제안은 실행이 아니고" in text and "proposed_action" in text and "hypothesis" in text


def test_runbook_action_with_surviving_evidence_is_kept():
    decision = propose.decide(_checked("restart_collector", 1), (_alert(),))
    assert (decision.action, decision.target, decision.dropped, decision.shown_number) == ("restart", "collector", "", 1)


@pytest.mark.parametrize(
    ("action", "hypothesis", "alerts", "reason"),
    [
        ("restart_collector", 2, [_alert()], "no_evidence"),  # 근거가 버려진 후보
        ("restart_collector", 0, [_alert()], "no_evidence"),
        ("restart_risk", 1, [_alert()], "not_runbook_action"),  # 이 알람의 조치가 아님
        ("stop_collector", 1, [_alert("PodRestartingRepeatedly", container="risk")], "not_collector_restarts"),
        ("restart_collector", 1, [_alert("NodeDiskUsageHigh")], "not_runbook_action"),
    ],
)
def test_proposals_without_evidence_or_outside_the_runbook_are_dropped(action, hypothesis, alerts, reason):
    names = tuple(alert.name for alert in alerts)
    decision = propose.decide(_checked(action, hypothesis, alerts=names), tuple(alerts))
    assert decision.dropped == reason
    assert "버림" in propose.line(decision)


def test_none_is_no_proposal():
    decision = propose.decide(_checked("none", 0), (_alert(),))
    assert decision.none and propose.line(decision) == "*제안 조치* 없음"


def test_kept_proposal_goes_to_the_inbox_and_the_daemon_makes_the_same_request(tmp_path):
    world = World(tmp_path)
    alerts = (_alert(job="drill"),)
    decision = propose.decide(_checked("restart_collector", 1, why="<!channel> 체결 0"), alerts)
    sent = propose.submit(decision, alerts, world.store, "2026-12-12T11:00:00+09:00", world.clock())
    assert sent.request_id and sent.drill
    line = propose.line(sent)
    assert sent.request_id in line and "승인해야 실행" in line and "<!channel>" not in line
    world.daemon.process_inbox()
    stored = world.store.load(sent.request_id)
    assert stored is not None
    request = stored[0]
    assert (request.action, request.target, request.drill, request.origin) == (
        "restart", "collector", True, "ai:2026-12-12T11:00:00+09:00")
    assert request.alerts == ("CollectorNoTradeInSession",)
    assert world.write.calls == []  # 제안만으로는 아무것도 실행되지 않는다


def test_start_is_proposed_only_when_the_alert_says_collector_is_down():
    down = _alert(deployment="collector")
    kept = propose.decide(_checked("start_collector", 1), (down,))
    assert (kept.action, kept.target, kept.dropped) == ("start", "collector", "")
    quiet = propose.decide(_checked("start_collector", 1), (_alert(),))  # 체결 없음 알람에는 되살림을 붙이지 않는다
    assert quiet.dropped == "not_collector_down" and "0대라는 알람이 아님" in propose.line(quiet)
    other = propose.decide(_checked("start_collector", 1), (_alert("NodeDiskUsageHigh", deployment="collector"),))
    assert other.dropped == "not_runbook_action"


def test_proposal_is_not_sent_when_the_executor_is_not_connected():
    decision = propose.decide(_checked("restart_collector", 1), (_alert(),))
    sent = propose.submit(decision, (_alert(),), None, "run", _alert().starts_at)
    assert sent.dropped == "disabled" and "실행기 연결 안 됨" in propose.line(sent)


def test_stale_proposals_are_dropped_by_the_daemon(tmp_path):
    world = World(tmp_path)
    decision = propose.decide(_checked("restart_collector", 1), (_alert(),))
    propose.submit(decision, (_alert(),), world.store, "run", world.clock() - timedelta(seconds=601))
    world.daemon.process_inbox()
    assert world.store.ids() == []
    assert world.audit.lines()[-1]["detail"]["reason"] == "stale"


def test_report_carries_the_proposal_line_even_when_the_body_is_cut():
    checked = _checked("restart_collector", 1)
    alerts = (_alert(),)
    sent = propose.Proposal("restart", "collector", "합성", 1, request_id="a1b2c3d4")
    long = checked.report.model_copy(update={"not_checked": ["가" * 200] * 5, "summary": "나" * 300})
    from dataclasses import replace

    message = slack.format_report(alerts, replace(checked, report=long), "https://example.invalid/", propose.line(sent))
    assert "*제안 조치* collector 재시작" in message and "a1b2c3d4" in message
    assert len(message) <= slack.MAX_CHARS


def test_responder_end_to_end_writes_the_proposal_file(tmp_path, monkeypatch):
    from ops_agent.responder import cli
    from ops_agent.responder.config import load
    from ops_agent.responder.state import State

    data = copy.deepcopy(BASE)
    data["proposed_action"] = {"action": "restart_collector", "hypothesis": 1, "why": "합성"}
    outcome = investigate.Outcome(status="ok", report=schema.Report.model_validate(data), calls=CALLS)
    sent: list[str] = []
    store = Store(tmp_path / "actions")
    alert = _alert()
    now = alert.starts_at + timedelta(minutes=1)
    responder = cli.Responder(
        load(), State(None), tmp_path / "data", claude=["unused"], send=lambda text: sent.append(text) or True,
        clock=lambda: now, sleep=lambda s: None, investigator=lambda *a, **k: outcome, actions_store=store,
    )
    responder.handle([alert])
    items = store.take()
    assert len(items) == 1 and items[0][1]["kind"] == "proposal"
    assert items[0][1]["proposal"]["action"] == "restart" and items[0][1]["origin"].startswith("ai:")
    assert "*제안 조치* collector 재시작" in sent[0]
