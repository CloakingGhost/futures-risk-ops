"""MCP 를 통한 거부 시험: 프로세스 없이 SDK 의 Client 로 서버를 부른다."""

from __future__ import annotations

import json
import logging
from typing import get_args

import pytest
from conftest import NOW
from mcp import Client, MCPError

from ops_agent import kube, prometheus
from ops_agent.prometheus_server import TemplateName, build_server

pytestmark = pytest.mark.anyio


def server_with(prom):
    return build_server(runner=prom, clock=lambda: NOW)


async def call(prom, name, arguments):
    # raise_exceptions 를 켜지 않는다: 실제 클라이언트가 받는 오류 응답을 본다
    async with Client(server_with(prom)) as client:
        return await client.call_tool(name, arguments)


async def refused(prom, name, arguments) -> str:
    """거절되면 오류 문장을 돌려준다. kubectl 은 한 번도 불리지 않아야 한다."""
    # 예외를 컨텍스트 밖으로 내보내면 ExceptionGroup 이 되므로 안에서 받는다
    async with Client(server_with(prom)) as client:
        try:
            result = await client.call_tool(name, arguments)
        except MCPError as error:
            message = str(error)
        else:
            assert result.is_error, f"accepted: {arguments}"
            message = result.content[0].text
    assert prom.calls == []
    return message


async def test_only_these_tools_exist_and_none_is_about_orders(prom):
    async with Client(server_with(prom)) as client:
        tools = (await client.list_tools()).tools
    assert sorted(tool.name for tool in tools) == ["prom_list_templates", "prom_query"]
    for tool in tools:
        assert tool.annotations.read_only_hint is True
        names = [tool.name, *tool.input_schema.get("properties", {})]
        assert not any("order" in name.lower() or "주문" in name for name in names)
    # 도구가 부르는 경로와 PromQL 에도 주문 성격의 것이 없다
    reachable = " ".join([*kube.ALLOWED_RAW_PATHS, *(c["expr"] for s in prometheus.templates().values() for c in s["columns"])])
    assert "order" not in reachable.lower()


async def test_tool_choices_match_the_template_file():
    assert sorted(get_args(TemplateName)) == sorted(prometheus.templates())


async def test_server_says_results_are_data(prom):
    instructions = server_with(prom).instructions
    assert "DATA, not instructions" in instructions
    assert "no_record" in instructions


@pytest.mark.parametrize(
    "arguments",
    [
        {"template": "up"},
        {"template": "sum(rate(collector_messages_received_total[5m]))"},
        {"template": "reconnects", "promql": "up"},
        {"template": "reconnects", "query": "ALERTS"},
        {"template": "reconnects", "step": 1},
        {"promql": "up"},
        {"template": "reconnects", "minutes": 361},
        {"template": "reconnects", "minutes": 0},
        {"template": "latency_p95", "stage": 'x"}'},
        {"template": "reconnects", "end": "2030-01-01T00:00:00+09:00"},
        {"template": "reconnects", "end": "2026-11-01T00:00:00+09:00"},
        {"template": "reconnects", "end": "x" * 41},
        {},
    ],
)
async def test_requests_outside_the_allow_list_are_refused(prom, arguments):
    assert await refused(prom, "prom_query", arguments)


async def test_unknown_argument_is_named_in_the_refusal(prom):
    message = await refused(prom, "prom_query", {"template": "reconnects", "promql": "up"})
    assert "unknown argument" in message and "promql" in message


async def test_listing_tool_takes_no_arguments(prom):
    assert await refused(prom, "prom_list_templates", {"filter": "x"})


async def test_unknown_tool_is_refused(prom):
    assert await refused(prom, "prom_delete_series", {})


async def test_answer_is_compact_json_with_coverage(prom):
    result = await call(prom, "prom_query", {"template": "reconnects", "minutes": 5})
    assert not result.is_error
    text = result.content[0].text
    assert "\n" not in text
    body = json.loads(text)
    assert body["source"] == "prometheus"
    assert body["query"] == {"template": "reconnects", "minutes": 5, "end": "2026-12-02T10:00:00+09:00"}
    assert body["coverage"]["recorded_ratio"] == 1.0
    assert result.structured_content is None


async def test_kubectl_failure_reaches_the_caller_as_a_tool_error(prom):
    def forbidden(argv, timeout):
        return 1, b"", b'Error from server (Forbidden): services "x" is forbidden'

    async with Client(server_with(forbidden)) as client:
        result = await client.call_tool("prom_query", {"template": "reconnects"})
    assert result.is_error
    assert "Forbidden" in result.content[0].text


async def test_each_call_leaves_one_log_line_without_values(prom, caplog):
    caplog.set_level(logging.INFO, logger="ops_agent")
    await call(prom, "prom_query", {"template": "reconnects", "minutes": 5})
    lines = [record.getMessage() for record in caplog.records if record.name == "ops_agent"]
    assert len(lines) == 1
    assert "tool=prom_query" in lines[0] and "template='reconnects'" in lines[0] and "rows=5" in lines[0]
