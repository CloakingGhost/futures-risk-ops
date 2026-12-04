"""claude -p 실행기. 실제 claude 대신 tests/fake_claude.py(합성 stream-json)를 실제 프로세스로 띄운다. 네트워크·구독을 쓰지 않는다."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from ops_agent.responder import investigate, schema
from ops_agent.responder.config import load

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]
SCHEMA = schema.json_schema(load().alerts)


@pytest.fixture
def run(tmp_path, monkeypatch):
    def go(scenario: str, timeout: float = 20):
        monkeypatch.setenv("FAKE_CLAUDE_SCENARIO", scenario)
        monkeypatch.setenv("FAKE_CLAUDE_DUMP", str(tmp_path / "dump.json"))
        monkeypatch.setenv("FAKE_CLAUDE_COUNTER", str(tmp_path / "counter"))
        return investigate.investigate(
            "합성 지시문", claude=FAKE, model="sonnet", schema=SCHEMA, data_dir=tmp_path / "data", timeout=timeout
        )

    return go


def dump(tmp_path) -> dict:
    return json.loads((tmp_path / "dump.json").read_text(encoding="utf-8"))


def test_ok_run_returns_the_report_tool_calls_and_usage(run):
    outcome = run("ok")
    assert outcome.status == "ok" and outcome.report is not None
    assert [call.tool for call in outcome.calls] == ["prom_query", "loki_search", "k8s_events"]
    assert outcome.calls[2].is_error  # 도구 오류도 기록한다(근거로는 쓰지 않는다)
    assert (outcome.turns, outcome.duration_ms, outcome.model) == (4, 1234, "claude-sonnet-fake")
    assert outcome.usage == {
        "input_tokens": 10,
        "output_tokens": 20,
        "cache_read_input_tokens": 30,
        "cache_creation_input_tokens": 40,
    }


def test_structured_output_that_breaks_the_schema_is_a_schema_failure(run):
    outcome = run("schema")
    assert outcome.status == "schema" and outcome.report is None and "schema error" in outcome.detail


def test_timeout_ends_the_whole_process_tree(run):
    started = time.monotonic()
    outcome = run("sleep", timeout=2)
    assert outcome.status == "timeout"
    assert time.monotonic() - started < 20  # 60초 자는 가짜를 기다리지 않는다


@pytest.mark.parametrize(("scenario", "status"), [("limit", "limit"), ("auth", "auth"), ("crash", "error")])
def test_failures_are_told_apart(run, scenario, status):
    assert run(scenario).status == status


@pytest.mark.parametrize("scenario", ["extra_tool", "forbidden_call"])
def test_a_tool_outside_the_seven_stops_the_run_at_once(run, scenario):
    started = time.monotonic()
    outcome = run(scenario, timeout=60)
    assert outcome.status == "boundary" and outcome.report is None
    assert time.monotonic() - started < 20  # 30초 자는 가짜를 기다리지 않고 끊는다


def test_child_gets_no_webhook_api_key_or_session_link_and_runs_in_an_empty_folder(run, tmp_path, monkeypatch):
    monkeypatch.setenv("SLACK_AI_WEBHOOK", "https://example.invalid/synthetic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-not-a-key")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "synthetic")
    run("ok")
    seen = dump(tmp_path)
    assert not seen["has_webhook"] and not seen["has_anthropic"] and not seen["has_session"]
    work = tmp_path / "data" / "work"
    assert Path(seen["cwd"]).resolve() == work.resolve()
    assert list(work.iterdir()) == []


def test_the_real_command_line_and_mcp_config(run, tmp_path):
    run("ok")
    argv = dump(tmp_path)["argv"]
    assert argv[:2] == ["-p", "합성 지시문"]
    config_path = Path(argv[argv.index("--mcp-config") + 1])
    servers = json.loads(config_path.read_text(encoding="utf-8"))["mcpServers"]
    assert sorted(servers) == ["mw-k8s", "mw-loki", "mw-prometheus"]
    for server in servers.values():
        directory = Path(server["args"][server["args"].index("--directory") + 1])
        assert directory.is_absolute() and (directory / "pyproject.toml").exists()
    assert json.loads(argv[argv.index("--json-schema") + 1]) == SCHEMA


def test_version_is_read_once_and_unknown_when_missing(tmp_path):
    assert investigate.claude_version(FAKE) == "9.9.9 (Claude Code fake)"
    assert investigate.claude_version([str(tmp_path / "no-such-claude")]) == "unknown"


def test_missing_claude_is_an_error_not_a_crash(tmp_path):
    outcome = investigate.investigate(
        "x", claude=[str(tmp_path / "no-such-claude")], model="sonnet", schema=SCHEMA, data_dir=tmp_path, timeout=5
    )
    assert outcome.status == "error" and "cannot start claude" in outcome.detail
