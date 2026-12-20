"""U7 M3: 보고의 구분(origin)·런북 조치 번호(runbook_step), 지시문의 런북 조치 목록. 값은 모두 합성이다."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from ops_agent.responder import prompt, schema, slack
from ops_agent.responder.poll import Alert
from test_responder_slack import BASE, verified

START = datetime(2026, 12, 5, 7, 10, 3, tzinfo=timezone.utc)
ALERT = Alert("CollectorNoTradeInSession", "fp", START, labels={"alertname": "CollectorNoTradeInSession"})


def test_schema_requires_origin_and_step_but_reads_old_reports():
    props = schema.json_schema(("CollectorNoTradeInSession",))
    assert {"origin", "runbook_step"} <= set(props["required"])
    assert props["properties"]["origin"]["enum"] == list(schema.ORIGINS)
    old = verified().report  # U7 전 형식: 두 칸이 없다
    assert old.origin == "unknown" and old.runbook_step == 0
    with pytest.raises(ValidationError):
        verified(origin="somewhere")
    with pytest.raises(ValidationError):
        verified(runbook_step=12)


def test_report_shows_origin_and_step():
    text = slack.format_report((ALERT,), verified(origin="external", runbook_step=1), BASE)
    assert "*구분* 외부(KIS·회선·시장)" in text
    assert "CollectorNoTradeInSession> 조치 1" in text
    assert "조치 0" not in slack.format_report((ALERT,), verified(), BASE)


def test_prompt_lists_numbered_runbook_steps_for_the_alerts():
    steps = prompt.runbook_steps("CollectorNoTradeInSession")
    assert [s[:2] for s in steps] == ["1.", "2.", "3.", "4.", "5."]  # 저장소의 실제 런북 ① 조치 절
    text = prompt.build((ALERT,), START, 30)
    assert "## 런북 조치: CollectorNoTradeInSession" in text and steps[0] in text
    assert "runbook_step" in text and "not_incident" in text
    assert prompt.runbook_steps("NoSuchAlert") == []


def test_every_runbook_has_numbered_steps():
    for path in Path(prompt.RUNBOOK_DIR).glob("*.md"):
        if path.stem != "README":
            assert 1 <= len(prompt.runbook_steps(path.stem)) <= schema.MAX_RUNBOOK_STEP, path.stem


def test_replay_prompt_does_not_say_faults_were_injected():
    text = prompt.build((ALERT,), START, 30, replay=True)
    assert "장애를 넣었다" not in text and "리플레이 연습 환경" in text


def test_rule_10_puts_market_halt_only_under_not_incident():
    """2026-12-18 사용자 결정 Q2: 시장 정지 = not_incident, external = KIS·회선. 같은 지표면 unknown."""
    text = prompt.build((ALERT,), START, 30)
    rule = next(line for line in text.splitlines() if line.startswith("10. origin"))
    external = rule.split("external(", 1)[1].split(")", 1)[0]
    assert "KIS" in external and "회선" in external and "시장" not in external
    assert "시장 매매가 멈춘" in rule.split("not_incident(", 1)[1] and "지표가 같을 때" in rule


def test_no_runbook_step_is_cut_in_the_prompt():
    """1회차에서 ①-3·⑦-3 이 160자에서 잘렸다(2026-12-18 Q5). 지금은 모든 단계가 통째로 들어간다."""
    for path in Path(prompt.RUNBOOK_DIR).glob("*.md"):
        if path.stem == "README":
            continue
        section = path.read_text(encoding="utf-8").split("## 조치", 1)[1].split("\n## ", 1)[0]
        full = [line.strip() for line in section.splitlines() if line.strip()[:1].isdigit()]
        assert prompt.runbook_steps(path.stem) == full, path.stem


def test_rule_9_stop_needs_the_collector_failing_now_not_just_the_alert():
    text = prompt.build((ALERT,), START, 30)
    rule = next(line for line in text.splitlines() if line.startswith("9. proposed_action"))
    stop = rule.split("stop_collector(", 1)[1]
    assert "지금도 스스로 뜨지 못하는" in stop and "60초" in stop and "알람만으로는 근거가 아니다" in stop
    assert "받고 있으면 none" in stop
