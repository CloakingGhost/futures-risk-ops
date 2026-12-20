"""응답기 전체 흐름: 새 발생 → 조사(가짜 claude) → 근거 대조 → Slack(가짜 보내기) → 기록. 값은 합성이다."""

from __future__ import annotations

import dataclasses
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ops_agent.responder import cli, investigate, poll, schema
from ops_agent.responder.config import load
from ops_agent.responder.state import State

FAKE = str(Path(__file__).with_name("fake_claude.py"))
FIXTURE = Path(__file__).parent / "fixtures" / "alert-notrade.json"
T0 = datetime(2026, 12, 5, 7, 10, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def alert(name="CollectorNoTradeInSession", fp="fp1", seconds=0, **labels) -> poll.Alert:
    return poll.Alert(name, fp, T0 + timedelta(seconds=seconds), labels={"alertname": name, **labels})


@pytest.fixture
def setup(tmp_path, monkeypatch):
    sent: list[str] = []
    clock = Clock(T0 + timedelta(seconds=20))

    def make(scenario="ok", state_path=None, send_ok=True, investigator=None):
        monkeypatch.setenv("FAKE_CLAUDE_SCENARIO", scenario)
        monkeypatch.setenv("FAKE_CLAUDE_COUNTER", str(tmp_path / "counter"))

        def send(text):
            sent.append(text)
            return send_ok

        responder = cli.Responder(
            load(),
            State(state_path),
            tmp_path / "data",
            claude=[sys.executable, FAKE],
            send=send,
            clock=clock,
            sleep=clock.sleep,
            version="9.9.9",
            **({"investigator": investigator} if investigator else {}),
        )
        return responder

    return make, sent, clock, tmp_path


def records(tmp_path) -> list[dict]:
    files = list((tmp_path / "data").glob("runs-*.jsonl"))
    return [json.loads(line) for file in files for line in file.read_text(encoding="utf-8").splitlines()]


def test_new_alert_is_investigated_verified_and_posted_after_the_original_alert(setup):
    make, sent, clock, tmp_path = setup
    make("ok").handle([alert(job="drill")])
    assert len(sent) == 1
    assert sent[0].startswith("[AI 분석] [시험] CollectorNoTradeInSession 12-05 16:10:00 KST")
    assert "근거 있는 원인 후보 없음" not in sent[0]
    (record,) = records(tmp_path)
    assert record["status"] == "ok" and record["drill"] and record["claude_version"] == "9.9.9"
    assert record["starts_at"] == "2026-12-05T16:10:00+09:00"
    # ① 은 원래 알람이 바로 가므로 기다리지 않고 올린다
    assert record["first_report_seconds"] < load().min_post_delay_seconds
    assert record["dropped_evidence"] == 0 and record["hypotheses"] == 1
    assert record["causes"] and record["origin"] in schema.ORIGINS and record["runbook"] and record["runbook_step"] >= 0
    assert record["attempts"][0]["usage"]["output_tokens"] == 20


def test_other_alerts_still_wait_for_the_original_alert(setup):
    """그 밖의 알람은 Alertmanager 가 30초 모으므로, 시작 뒤 35초보다 먼저 올리지 않는다."""
    make, _, _, tmp_path = setup
    other = dataclasses.replace(alert(), name="DbConnectionsHigh")
    make("ok").handle([other])
    assert records(tmp_path)[0]["first_report_seconds"] >= load().min_post_delay_seconds


def test_made_up_evidence_is_dropped_before_posting(setup):
    make, sent, _, tmp_path = setup
    make("bad_quote").handle([alert()])
    assert "지어낸 원인" not in sent[0]
    assert "버린 근거 2개, 버린 후보 1개" in sent[0]
    assert records(tmp_path)[0]["dropped_evidence"] == 2


def test_schema_failure_is_asked_again_once(setup):
    make, sent, _, tmp_path = setup
    make("schema_then_ok").handle([alert()])
    (record,) = records(tmp_path)
    assert [a["status"] for a in record["attempts"]] == ["schema", "ok"]
    assert sent[0].startswith("[AI 분석] CollectorNoTradeInSession")


@pytest.mark.parametrize(
    ("scenario", "attempts", "line"),
    [("schema", 2, "AI 분석 실패: schema"), ("crash", 2, "AI 분석 실패: error"), ("limit", 1, "AI 조사 실패(한도)"),
     ("auth", 1, "AI 분석 실패: auth")],
)
def test_failures_post_one_line_and_limit_is_not_retried(setup, scenario, attempts, line):
    make, sent, _, tmp_path = setup
    make(scenario).handle([alert()])
    (record,) = records(tmp_path)
    assert len(record["attempts"]) == attempts
    assert len(sent) == 1 and line in sent[0] and "\n" not in sent[0]


def test_same_occurrence_is_investigated_once_even_after_a_restart(setup):
    make, sent, clock, tmp_path = setup
    path = tmp_path / "state.json"
    make("ok", state_path=path).handle([alert()])
    clock.sleep(15)
    make("ok", state_path=path).handle([alert()])  # 새 응답기, 같은 상태 파일, 같은 알람이 아직 울림
    assert len(sent) == 1 and len(records(tmp_path)) == 1


def test_resolved_and_renotified_alerts_cause_nothing(setup):
    make, sent, _, _ = setup
    responder = make("ok")
    responder.handle([alert()])
    responder.handle([])  # 해소: 목록에서 빠진다
    responder.handle([alert()])  # 재알림(같은 발생)
    assert len(sent) == 1


def test_hourly_cap_posts_one_skip_line_an_hour(setup):
    make, sent, clock, _ = setup
    calls = []

    def investigator(prompt, **kwargs):
        calls.append(prompt)
        return investigate.Outcome(status="limit")

    responder = make(investigator=investigator)
    for index in range(6):
        responder.handle([alert(fp=f"fp{index}", seconds=int((clock.now - T0).total_seconds()))])
        clock.sleep(120)
    assert len(calls) == 4
    assert sum("상한: 시간당" in text for text in sent) == 1


def test_alert_first_seen_long_after_its_start_is_skipped_as_late(setup):
    make, sent, clock, _ = setup
    clock.now = T0 + timedelta(minutes=45)
    make("ok").handle([alert()])
    assert len(sent) == 1 and "늦어서" in sent[0]


def test_failed_slack_post_is_recorded_without_a_posted_time(setup):
    make, _, _, tmp_path = setup
    make("ok", send_ok=False).handle([alert()])
    (record,) = records(tmp_path)
    assert record["posted_at"] is None and record["first_report_seconds"] is None


# ---- main ------------------------------------------------------------------------------------------


def test_main_refuses_to_start_without_the_webhook(monkeypatch, capsys, caplog):
    monkeypatch.delenv("SLACK_AI_WEBHOOK", raising=False)
    assert cli.main(["--once"], fetch=lambda targets: []) == 2
    assert "SLACK_AI_WEBHOOK is not set" in caplog.text


def test_once_dry_run_only_reads_and_prints_the_plan(tmp_path, capsys):
    def fetch(targets):
        return [alert(seconds=0), alert("DbConnectionsHigh", "fp2", seconds=10)]

    assert cli.main(["--once", "--dry-run", "--data-dir", str(tmp_path), "--claude", "no-such-claude"], fetch=fetch) == 0
    out = capsys.readouterr().out
    assert "target alerts firing: 2 (new: 2)" in out
    assert list(tmp_path.iterdir()) == []  # 상태 파일을 쓰지 않는다


def test_fixture_dry_run_investigates_and_prints_without_writing_state(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("SLACK_AI_WEBHOOK", raising=False)
    monkeypatch.setenv("FAKE_CLAUDE_SCENARIO", "ok")
    args = ["--fixture", str(FIXTURE), "--dry-run", "--data-dir", str(tmp_path), "--claude", FAKE]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert out.startswith("[AI 분석] CollectorNoTradeInSession ")
    assert not (tmp_path / "state.json").exists() and not list(tmp_path.glob("runs-*.jsonl"))


def test_log_file_gets_the_log_lines_instead_of_stderr(tmp_path, capsys):
    def down(targets):
        raise poll.PollError("kubectl failed (exit 1): synthetic")

    log_file = tmp_path / "logs" / "responder.log"
    try:
        code = cli.main(["--once", "--dry-run", "--data-dir", str(tmp_path), "--log-file", str(log_file)], fetch=down)
    finally:
        for handler in logging.getLogger().handlers[:]:  # 파일을 닫아 tmp_path 를 지울 수 있게
            handler.close()
            logging.getLogger().removeHandler(handler)
    assert code == 1
    assert "poll failed: kubectl failed (exit 1): synthetic" in log_file.read_text(encoding="utf-8")
    assert "poll failed" not in capsys.readouterr().err
