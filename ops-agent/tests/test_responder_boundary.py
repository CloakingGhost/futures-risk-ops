"""응답기 경계(S3): 모델에게 주는 도구·플래그, Alertmanager 읽기 모양, 대상 알람 목록. ./check.sh -k boundary 로 따로 돌릴 수 있다."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest
import yaml
from conftest import NOW
from mcp import Client

from ops_agent import k8s_server, kube, loki_server, prometheus_server
from ops_agent.responder import investigate, schema
from ops_agent.responder.config import load

PACKAGE = Path(kube.__file__).parent
REPO = PACKAGE.parents[1]
FORBIDDEN_FLAGS = ("--bare", "--dangerously-skip-permissions", "bypassPermissions", "--permission-mode", "--settings")


def command() -> list[str]:
    return investigate.build_command(
        ["claude"], "합성", model="sonnet", mcp_path=Path("/abs/mcp.json"), schema=schema.json_schema(load().alerts)
    )


def test_boundary_command_has_the_restricting_flags():
    argv = command()
    assert argv[argv.index("--tools") + 1] == ""
    for flag in ("--strict-mcp-config", "--restricted", "--no-session-persistence", "--json-schema"):
        assert flag in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert argv[argv.index("--model") + 1] == "sonnet"


def test_boundary_command_has_no_flag_that_widens_permissions():
    joined = " ".join(command())
    for flag in FORBIDDEN_FLAGS:
        assert flag not in joined


def test_boundary_allowed_tools_are_exactly_the_seven_read_tools():
    argv = command()
    start = argv.index("--allowedTools") + 1
    allowed = []
    for arg in argv[start:]:
        if arg.startswith("--"):
            break
        allowed.append(arg)
    assert sorted(allowed) == sorted(schema.TOOL_IDS) and len(allowed) == 7


@pytest.mark.anyio
async def test_boundary_the_seven_tools_are_what_the_three_servers_offer():
    offered = []
    for name, module in (("mw-prometheus", prometheus_server), ("mw-loki", loki_server), ("mw-k8s", k8s_server)):
        server = module.build_server(runner=lambda argv, timeout: (1, b"", b"unused"), clock=lambda: NOW)
        async with Client(server) as client:
            offered += [f"mcp__{name}__{tool.name}" for tool in (await client.list_tools()).tools]
    assert sorted(offered) == sorted(schema.TOOL_IDS)


def test_boundary_mcp_config_has_only_the_three_servers_run_with_python_dash_m():
    servers = investigate.mcp_config()["mcpServers"]
    assert sorted(servers) == ["mw-k8s", "mw-loki", "mw-prometheus"]
    for name, server in servers.items():
        # 응답기와 같은 python 을 바로 부른다(uv run 을 거치지 않음, 2026-12-13 U5 S7)
        assert Path(server["command"]) == Path(sys.executable).resolve()
        assert server["args"] == ["-m", f"ops_agent.{name.removeprefix('mw-')}_server"]
        assert set(server) == {"command", "args"}


def test_boundary_alertmanager_is_read_with_one_fixed_get_only():
    recorded = []

    def runner(argv, timeout):
        recorded.append(argv)
        return 0, b"[]", b""

    kube.run_kubectl(["get", "--raw", kube.ALERTMANAGER_ALERTS], runner=runner)
    assert recorded[0][:4] == list(kube.BASE_ARGS[:4])  # --as 읽기 계정
    am = kube.ALERTMANAGER_ALERTS.split("?")[0]
    for args in (
        ["get", "--raw", am],  # 다른 쿼리(침묵된 것까지 등)
        ["get", "--raw", am + "?active=true"],
        ["get", "--raw", am.replace("/api/v2/alerts", "/api/v2/silences")],
        ["create", "--raw", kube.ALERTMANAGER_ALERTS],
        ["get", "--raw", kube.ALERTMANAGER_ALERTS, "-v=9"],
    ):
        with pytest.raises(kube.KubectlError):
            kube.run_kubectl(args, runner=runner)
    assert len(recorded) == 1
    assert kube.ALERTMANAGER_ALERTS not in kube.ALLOWED_RAW_PATHS


def test_boundary_mcp_tools_cannot_reach_alertmanager():
    for path in PACKAGE.glob("*.py"):
        if path.name != "kube.py":
            assert "ALERTMANAGER" not in path.read_text(encoding="utf-8"), path.name
            assert "alertmanager" not in path.read_text(encoding="utf-8").lower(), path.name


def test_boundary_only_poll_reads_alertmanager_and_investigate_never_calls_kubectl():
    users = sorted(p.name for p in (PACKAGE / "responder").glob("*.py") if "ALERTMANAGER_ALERTS" in p.read_text(encoding="utf-8"))
    assert users == ["poll.py"]
    # 실행기는 kube 를 가져오지 않고, 코드의 문자열에 kubectl 이 없다(설명 주석은 제외)
    tree = ast.parse((PACKAGE / "responder" / "investigate.py").read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    assert "kube" not in imported
    docstring = ast.get_docstring(tree, clean=False)
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value != docstring]
    assert not any("kubectl" in value for value in strings)


def test_boundary_target_alerts_match_the_slack_route_and_the_rule_file():
    targets = sorted(load().alerts)
    values = yaml.safe_load((REPO / "deploy/monitoring/kube-prometheus-stack-values.yaml").read_text(encoding="utf-8"))
    route, drill = values["alertmanager"]["config"]["route"]["routes"]
    assert drill["receiver"] == "null" and drill["matchers"] == ['alertname = "ReplayCollectorNoTradeInSession"']
    matcher = re.fullmatch(r'alertname =~ "(.+)"', route["matchers"][0])
    rules = (REPO / "deploy/helm/margin-watch-rules/files/margin-watch.rules.yaml").read_text(encoding="utf-8")
    assert sorted(matcher.group(1).split("|")) == targets
    assert sorted(set(re.findall(r"^\s*- alert: (\w+)", rules, re.MULTILINE))) == targets  # ① 은 규칙이 둘이다
    # 기다리지 않고 보내는 갈래는 ① 하나이고, 받는 곳을 따로 정하지 않는다(위와 같은 #alerts)
    assert route["routes"] == [{"matchers": ['alertname = "CollectorNoTradeInSession"'], "group_wait": "0s"}]
    assert len(targets) == 8


def test_boundary_every_target_alert_has_a_runbook_and_a_hint():
    from ops_agent.responder.prompt import HINTS

    for name in load().alerts:
        assert (REPO / "docs" / "runbooks" / f"{name}.md").exists(), name
        assert name in HINTS


def test_boundary_secret_and_api_key_never_reach_the_child_environment():
    env = investigate.child_env(
        {"SLACK_AI_WEBHOOK": "x", "ANTHROPIC_API_KEY": "x", "anthropic_auth_token": "x", "PATH": "p", "UV_PROJECT_ENVIRONMENT": "v"}
    )
    assert env == {"PATH": "p", "UV_PROJECT_ENVIRONMENT": "v", **investigate.MCP_WAIT_ENV}


def test_child_environment_makes_claude_wait_for_the_mcp_servers():
    # 기다리지 않으면 첫 턴에 MCP 도구가 0개다(2026-12-13 U5 S7, Claude Code 2.1.346). 바깥 값보다 이 값이 이긴다
    env = investigate.child_env({"MCP_CONNECTION_NONBLOCKING": "true", "MCP_TIMEOUT": "1"})
    assert env["MCP_CONNECTION_NONBLOCKING"] == "false"
    assert int(env["MCP_TIMEOUT"]) >= 120000


def test_investigation_time_limit_leaves_room_after_waiting_for_the_mcp_servers():
    # 연결 대기를 다 쓴 뒤에도 모델이 조사할 시간이 2분은 남아야 한다(2026-12-14, 느린 PC 에서 서버 연결에 60초 넘게 걸림)
    assert load().timeout_seconds - investigate.MCP_TIMEOUT_SECONDS >= 120
