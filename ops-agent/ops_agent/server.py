"""MCP 서버 공통: 안내문, 모르는 인자 거부, 응답 직렬화, 오류 전달.

stdio 서버는 stdout 이 통신선이다. print 를 쓰지 않고 로그는 logging(stderr)으로만 남긴다.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from mcp import MCPError
from mcp.server.context import CallNext, ServerRequestContext
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import INVALID_PARAMS, ToolAnnotations

from ops_agent import common, kube

READ_ONLY = ToolAnnotations(read_only_hint=True)  # 표시일 뿐이다. 실제 경계는 kube.py 와 클러스터 권한이다


def make_server(name: str, about: str) -> MCPServer:
    """SDK 는 모르는 인자를 조용히 버린다. 그러면 자유 쿼리가 적용됐다고 착각할 수 있어 호출을 거절한다."""
    server = MCPServer(name, instructions=f"{about} {common.SAFETY_INSTRUCTIONS}")

    async def reject_unknown_arguments(ctx: ServerRequestContext[Any, Any], call_next: CallNext) -> Any:
        if ctx.method == "tools/call" and ctx.params:
            arguments = ctx.params.get("arguments") or {}
            for tool in await server.list_tools():
                if tool.name == ctx.params.get("name"):
                    unknown = sorted(set(arguments) - set(tool.input_schema.get("properties", {})))
                    if unknown:
                        raise MCPError(
                            code=INVALID_PARAMS,
                            message=f"unknown argument(s) for {tool.name}: {', '.join(unknown)[:200]}",
                        )
        return await call_next(ctx)

    server.middleware.append(reject_unknown_arguments)
    return server


def run_tool(tool: str, produce: Callable[[], dict[str, Any]], rows: Callable[[dict[str, Any]], int], **args: Any) -> str:
    """도구 한 번: 호출 기록을 남기고, 예상한 오류는 문장 그대로 돌려주고, 결과는 공백 없는 JSON 으로 만든다."""
    with common.call_log(tool, **args) as stats:
        try:
            result = produce()
        except (common.InputError, kube.KubectlError) as error:
            raise ToolError(str(error)) from None
        stats["rows"] = rows(result)
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))
