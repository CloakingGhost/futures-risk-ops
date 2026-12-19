"""잘못된 설정은 사람이 고친다(2026-12-19): 고칠 설정 안내, 조치 제안 막기, 같은 사고를 두 번 조사하지 않기. 값은 합성이다."""

from __future__ import annotations

import copy

import pytest
from actions_support import START, Clock

from ops_agent.responder import cli, investigate, poll, prompt, propose, schema, slack
from ops_agent.responder.config import load
from ops_agent.responder.state import State
from ops_agent.responder.verify import ToolCall, verify

LOG = "java.net.UnknownHostException: postgress"
CALLS = [ToolCall("k8s_logs", {}, LOG), ToolCall("k8s_describe", {}, "SPRING_DATASOURCE_URL:  jdbc:postgresql://postgress:5432/x")]
REPORT = {
    "summary": "합성 요약", "status_now": "ongoing", "origin": "internal", "runbook": "CollectorNoTradeInSession", "runbook_step": 5, "not_checked": [],
    "hypotheses": [{"cause": "DB 호스트 이름이 잘못됐다", "confidence": "높음",
                    "evidence": [{"source": "k8s", "tool": "k8s_logs", "args": "", "quote": LOG, "at": ""}]}],
    "proposed_action": {"action": "none", "hypothesis": 0, "why": ""},
    "manual_fix": {"setting": "SPRING_DATASOURCE_URL", "fix": "호스트 이름 <postgress> 를 확인해 고친다"},
}


def alert(name="CollectorNoTradeInSession", fp="fp1", **labels):
    return poll.Alert(name, fp, START, labels=labels)


CRASH = alert(reason="crashloop", container="collector")
RESTARTS = alert("PodRestartingRepeatedly", "fp2", container="collector")


def checked(**changes):
    return verify(schema.Report.model_validate({**copy.deepcopy(REPORT), **changes}), CALLS, ("CollectorNoTradeInSession",))


def test_the_setting_to_fix_is_shown_in_slack_and_escaped():
    text = slack.format_report((CRASH,), checked(), "https://example.invalid/")
    assert "*사람이 고칠 것* SPRING_DATASOURCE_URL: 호스트 이름 &lt;postgress&gt; 를 확인해 고친다" in text


@pytest.mark.parametrize("changes", [
    {"manual_fix": {"setting": "MADE_UP_SETTING", "fix": "지어낸 설정"}},
    {"manual_fix": {"setting": "SPRING_DATASOURCE_URL", "fix": " "}},
    {"manual_fix": {"setting": "", "fix": "이름 없음"}},
    {"hypotheses": []},
])
def test_made_up_or_unsupported_settings_are_dropped(changes):
    assert checked(**changes).report.manual_fix == schema.ManualFix()
    assert "사람이 고칠 것" not in slack.format_report((CRASH,), checked(**changes), "https://example.invalid/")


@pytest.mark.parametrize("action", ["restart_collector", "start_collector", "stop_collector"])
def test_no_action_survives_while_the_collector_cannot_start(action):
    report = checked(proposed_action={"action": action, "hypothesis": 1, "why": "합성"})
    assert propose.decide(report, (CRASH, RESTARTS)).dropped == "needs_fix"


def test_a_bad_setting_blocks_only_the_restart():
    """재시작은 같은 설정으로 다시 뜰 뿐이다. 되풀이해 죽는 collector 의 멈춤은 런북 ⑦ 이 허용한다(I1)."""
    def decided(action, **more):
        return propose.decide(checked(proposed_action={"action": action, "hypothesis": 1, "why": "합성"}, **more), (alert(), RESTARTS)).dropped
    nothing = {"setting": "", "fix": ""}
    assert decided("restart_collector") == "needs_fix" and decided("restart_collector", manual_fix=nothing) != "needs_fix"
    assert decided("stop_collector") == decided("stop_collector", manual_fix=nothing) == ""


def test_schema_and_prompt_ask_for_it():
    assert "manual_fix" in schema.json_schema(load().alerts)["required"]
    text = prompt.build((CRASH,), START, 30)
    assert all(sign in text for sign in ("Could not resolve placeholder", "Failed to bind properties", "UnknownHostException", "이름 오타"))
    assert "12. manual_fix" in text and text.index("11. runbook_step") < text.index("12. manual_fix") and "\n5. `collector 가 시작하지" in text


def test_the_restart_alert_of_the_same_incident_is_not_investigated_again(tmp_path):
    asked, sent, clock = [], [], Clock(START)

    def investigator(text, **kwargs):
        asked.append(text)
        return investigate.Outcome(status="ok", calls=CALLS, report=schema.Report.model_validate(REPORT))

    responder = cli.Responder(load(), State(tmp_path / "state.json"), tmp_path / "data", claude=[], send=lambda t: sent.append(t) or True,
                              clock=clock, sleep=clock.advance, investigator=investigator, replay_mode=True)
    responder.handle([CRASH])
    clock.advance(60)
    responder.handle([CRASH, RESTARTS])
    clock.advance(60)
    responder.handle([RESTARTS])  # 고친 뒤에도 30분 동안 남는 알람
    assert len(asked) == 1 and not any("PodRestartingRepeatedly" in t for t in sent)
    other = alert("PodRestartingRepeatedly", "fp3", container="risk")
    clock.advance(10)
    responder.handle([RESTARTS, other])  # 다른 컨테이너는 그대로 조사한다
    assert len(asked) == 2
