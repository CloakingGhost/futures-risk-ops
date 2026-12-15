"""응답기 리플레이 모드(U6 D5): Replay* 만, 접두어 떼기, 상태·기록 따로, 실 웹훅 안 읽음, MCP 대상 고정, 제안은 실행기에 안 넘김.
값은 모두 합성이다(웹훅 값에는 FAKE)."""

from __future__ import annotations

import copy
import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from actions_support import START
from ops_agent import kube
from ops_agent.actions.store import Store
from ops_agent.responder import cli, investigate, poll, prompt, propose, replay, schema
from ops_agent.responder.config import load
from ops_agent.responder.state import State
from ops_agent.responder.verify import ToolCall

FAKE = str(Path(__file__).with_name("fake_claude.py"))
REAL_FIXTURE = Path(__file__).parent / "fixtures" / "alert-notrade.json"
PROM = '{"status":"subscribed_but_silent","received_volume":0}'


@pytest.fixture(autouse=True)
def _restore_target(monkeypatch):
    """cli.main(--target replay) 가 os.environ 에 넣는 MW_TARGET_NAMESPACE 를 시험 뒤 원래대로(없음) 돌린다."""
    monkeypatch.setenv(kube.TARGET_ENV, "margin-watch")
    monkeypatch.delenv(kube.TARGET_ENV)


def replay_fixture(tmp_path: Path, *, env: str | None = "replay") -> Path:
    items = json.loads(REAL_FIXTURE.read_text(encoding="utf-8"))
    item = items[0]
    item["labels"]["alertname"] = "ReplayCollectorNoTradeInSession"
    item["labels"]["namespace"] = "margin-watch-replay"
    if env:
        item["labels"]["env"] = env
    item["receivers"] = [{"name": "null"}]
    real = copy.deepcopy(items[0])  # 같은 파일에 실 알람도 하나: 리플레이 모드는 무시해야 한다
    real["labels"] = {"alertname": "CollectorNoTradeInSession", "namespace": "margin-watch"}
    real["fingerprint"] = "0000synthetic0002"
    path = tmp_path / "replay-alerts.json"
    path.write_text(json.dumps([item, real]), encoding="utf-8")
    return path


def test_real_responder_never_reads_replay_alerts():
    cfg = load()
    assert not any(name.startswith(replay.PREFIX) for name in cfg.alerts)
    body = json.dumps([{"labels": {"alertname": "ReplayCollectorNoTradeInSession", "env": "replay"},
                        "fingerprint": "fpFAKE", "startsAt": "2026-12-05T07:10:03Z", "status": {"state": "active"}}])
    assert poll.parse_alerts(body, cfg.alerts) == []


def test_replay_reads_only_prefixed_alerts_with_the_replay_label_and_strips_the_prefix(tmp_path):
    body = replay_fixture(tmp_path).read_text(encoding="utf-8")
    alerts = replay.parse(body, load().alerts)
    assert [a.name for a in alerts] == ["CollectorNoTradeInSession"]
    assert alerts[0].labels["namespace"] == "margin-watch-replay"
    # env=replay 가 없으면(이름만 흉내낸 알람) 버린다
    assert replay.parse(replay_fixture(tmp_path, env=None).read_text(encoding="utf-8"), load().alerts) == []


def test_replay_fixture_run_goes_to_files_with_its_own_dir_and_target(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SLACK_AI_WEBHOOK", "https://hooks.slack.com/services/FAKEREAL/FAKE/FAKE")
    monkeypatch.delenv("SLACK_REPLAY_WEBHOOK", raising=False)
    monkeypatch.setenv("FAKE_CLAUDE_SCENARIO", "ok")
    dump = tmp_path / "dump.json"
    monkeypatch.setenv("FAKE_CLAUDE_DUMP", str(dump))
    posted: list[str] = []
    monkeypatch.setattr(cli.slack, "post", lambda url, text: posted.append(url))
    data = tmp_path / "replay-data"
    args = ["--target", "replay", "--fixture", str(replay_fixture(tmp_path)), "--data-dir", str(data), "--claude", FAKE]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert out.startswith("[리플레이] [AI 분석] CollectorNoTradeInSession")
    assert posted == []  # 실 웹훅을 읽지 않았고 #replay 웹훅도 없다
    reports = list((data / "reports").glob("*.md"))
    assert len(reports) == 1 and "[리플레이]" in reports[0].read_text(encoding="utf-8")
    run = [json.loads(line) for f in data.glob("runs-*.jsonl") for line in f.read_text(encoding="utf-8").splitlines()]
    assert run and run[0]["target"] == "replay" and run[0]["alerts"] == ["CollectorNoTradeInSession"]
    seen = json.loads(dump.read_text(encoding="utf-8"))
    assert seen["target_namespace"] == "margin-watch-replay"  # MCP 서버가 물려받는 값
    assert not seen["has_webhook"] and not seen["has_replay_webhook"]
    prompt_text = seen["argv"][seen["argv"].index("-p") + 1]
    assert "margin-watch-replay" in prompt_text and "리플레이 연습" in prompt_text


def test_replay_posts_to_the_replay_webhook_only(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SLACK_AI_WEBHOOK", "https://hooks.slack.com/services/FAKEREAL/FAKE/FAKE")
    monkeypatch.setenv("SLACK_REPLAY_WEBHOOK", "https://hooks.slack.com/services/FAKEREPLAY/FAKE/FAKE")
    monkeypatch.setenv("FAKE_CLAUDE_SCENARIO", "ok")
    posted: list[str] = []
    monkeypatch.setattr(cli.slack, "post", lambda url, text: posted.append((url, text)))
    args = ["--target", "replay", "--fixture", str(replay_fixture(tmp_path)), "--data-dir", str(tmp_path / "d"),
            "--claude", FAKE]
    assert cli.main(args) == 0
    assert [url for url, _ in posted] == ["https://hooks.slack.com/services/FAKEREPLAY/FAKE/FAKE"]
    assert posted[0][1].startswith("[리플레이] ")


def test_replay_webhook_must_be_https(monkeypatch, caplog):
    monkeypatch.setenv("SLACK_REPLAY_WEBHOOK", "http://FAKE")
    assert cli.main(["--target", "replay", "--once"], fetch=lambda names: []) == 2
    assert "SLACK_REPLAY_WEBHOOK must be an https URL" in caplog.text and "FAKE" not in caplog.text


def test_replay_once_dry_run_polls_replay_names(tmp_path, monkeypatch, capsys):
    asked: list[tuple[str, ...]] = []

    def fetch(names):
        asked.append(tuple(names))
        return [poll.Alert("ReplayDbConnectionsHigh", "fpFAKE", START, labels={"env": "replay"}),
                poll.Alert("ReplayDbConnectionsHigh", "fpFAKE2", START, labels={})]

    assert cli.main(["--target", "replay", "--once", "--dry-run", "--data-dir", str(tmp_path)], fetch=fetch) == 0
    assert all(name.startswith("Replay") for name in asked[0]) and len(asked[0]) == len(load().alerts)
    assert "target alerts firing: 1 (new: 1)" in capsys.readouterr().out


def test_replay_proposal_stays_in_the_report_and_never_reaches_the_executor(tmp_path):
    data = {
        "summary": "합성 요약", "status_now": "ongoing",
        "hypotheses": [{"cause": "합성 원인", "confidence": "보통",
                        "evidence": [{"source": "metric", "tool": "prom_query", "args": "", "quote": "subscribed_but_silent", "at": ""}]}],
        "runbook": "CollectorNoTradeInSession", "not_checked": [],
        "proposed_action": {"action": "restart_collector", "hypothesis": 1, "why": "합성 근거"},
    }

    def investigator(text, **kwargs):
        outcome = investigate.Outcome(status="ok", calls=[ToolCall("prom_query", {}, PROM)])
        outcome.report = schema.Report.model_validate(data)
        return outcome

    sent: list[str] = []
    store = Store(tmp_path / "actions")
    responder = cli.Responder(
        load(), State(None), tmp_path / "data", claude=[sys.executable, FAKE], send=lambda t: sent.append(t) or True,
        clock=lambda: START + timedelta(seconds=40), sleep=lambda s: None, investigator=investigator,
        actions_store=store, replay_mode=True,
    )
    responder.handle([poll.Alert("CollectorNoTradeInSession", "fpFAKE", START, labels={"env": "replay"})])
    assert len(sent) == 1
    assert "재시작" in sent[0] or "collector" in sent[0]
    assert "실행기에 넘기지 않는다" in sent[0] and "#approvals" not in sent[0]
    assert not any((tmp_path / "actions").rglob("*.json"))  # 받은편지함에 아무것도 없다


def test_prompt_marks_the_replay_environment():
    a = poll.Alert("DbConnectionsHigh", "fpFAKE", START)
    assert "margin-watch-replay" not in prompt.build((a,), START, 30)
    assert "margin-watch-replay" in prompt.build((a,), START, 30, replay=True)


def test_child_env_drops_both_webhooks():
    env = investigate.child_env({"SLACK_AI_WEBHOOK": "FAKE1", "SLACK_REPLAY_WEBHOOK": "FAKE2", "MW_TARGET_NAMESPACE": "margin-watch-replay"})
    assert "SLACK_AI_WEBHOOK" not in env and "SLACK_REPLAY_WEBHOOK" not in env
    assert env["MW_TARGET_NAMESPACE"] == "margin-watch-replay"


def test_replay_data_dir_is_separate_from_the_real_one():
    from ops_agent.responder.state import default_data_dir
    assert replay.default_data_dir() != default_data_dir()
    assert replay.default_data_dir().parts[-2:] == ("replay", "responder")
