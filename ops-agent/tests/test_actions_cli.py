"""CLI: 제안 → 실행기 한 번 → 목록, PC 승인, 긴급 중단·재개, 설정 검사. 값은 합성, 클러스터 없이."""

from __future__ import annotations

from pathlib import Path

import pytest
from actions_support import CLI_USER, Clock, Kubectl, closed_market, deployment

from ops_agent.actions import cli
from ops_agent.actions import config as config_mod
from ops_agent.actions.store import Store


@pytest.fixture
def env(tmp_path, monkeypatch):
    """실제 kubectl·지표 대신 가짜를 넣는다."""
    write, read = Kubectl(), Kubectl(out=deployment())
    clock = Clock()
    monkeypatch.setattr(cli, "cli_user", lambda: CLI_USER)
    monkeypatch.setattr(cli, "read_facts", lambda now, env: closed_market(now, collector_replicas=0 if env == "replay" else 1))
    monkeypatch.setattr(cli, "slack_runtime", lambda disabled, *rest: None)  # 이 파일은 CLI 승인만 본다
    original = cli.Executor

    def executor(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        kwargs.update(write_runner=write, read_runner=read, sleep=lambda s: None)
        return original(*args, **kwargs)

    monkeypatch.setattr(cli, "Executor", executor)
    data = tmp_path / "actions"

    def run(*args: str) -> int:
        return cli.main(["--data-dir", str(data), *args], clock=clock)

    return run, Store(data), write, clock


def test_propose_then_cli_approve_runs_a_drill_as_dry_run(env, capsys):
    run, store, write, _ = env
    assert run("propose", "restart", "risk", "--reason", "합성 시험", "--drill") == 0
    assert run("run", "--once") == 0
    request_id = store.ids()[0]
    assert run("approve", request_id) == 0
    assert run("run", "--once") == 0
    assert write.calls and write.calls[0][-1] == "--dry-run=server"
    assert run("list") == 0
    assert f"{request_id} restart risk [drill] state=executed_dry_run" in capsys.readouterr().out
    assert run("verify-audit", "--check-approvals") == 0


def test_stop_takes_effect_before_the_daemon_runs_and_resume_needs_confirm(env):
    run, store, write, _ = env
    run("propose", "restart", "risk", "--reason", "합성")
    run("run", "--once")
    request_id = store.ids()[0]
    assert run("stop", "--reason", "합성 중단") == 0
    assert store.kill_engaged()
    run("approve", request_id)
    run("run", "--once")
    assert write.calls == []
    assert run("resume") == 2  # --confirm 없이는 거절
    assert store.kill_engaged()
    assert run("resume", "--confirm") == 0
    run("run", "--once")
    assert not store.kill_engaged()


def test_bad_request_id_is_refused_by_the_cli(env):
    run, *_ = env
    assert run("approve", "../../etc") == 2


def test_broken_audit_log_engages_the_kill_switch_at_start(env):
    run, store, _, _ = env
    run("run", "--once")
    path = next(store.audit_dir.glob("audit-*.jsonl"))
    path.write_text(path.read_text(encoding="utf-8").replace("daemon_started", "daemon_startet", 1), encoding="utf-8",
                    newline="\n")
    assert run("run", "--once") == 1
    assert store.kill_engaged()


def test_shipped_config_loads_and_bad_values_are_refused(tmp_path):
    cfg = config_mod.load()
    assert cfg.expiry_seconds == 600 and cfg.collector_actions_enabled is True
    assert cfg.quiet_windows == ((15 * 60 + 55, 16 * 60 + 10),)
    text = Path(config_mod.DEFAULT_CONFIG).read_text(encoding="utf-8")
    for old, new in [("expiry_seconds: 600", "expiry_seconds: 0"),
                     ("collector_actions_enabled: true", "collector_actions_enabled: 1"),
                     ('"15:55-16:10"', '"16:10-15:55"'),
                     ("sweep_seconds: 15", "sweep_seconds: 15\nextra: 1")]:
        bad = tmp_path / "bad.yaml"
        bad.write_text(text.replace(old, new), encoding="utf-8")
        with pytest.raises(config_mod.ConfigError):
            config_mod.load(bad)
