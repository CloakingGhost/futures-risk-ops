"""보고 모양. 같은 상수로 CLI 에 줄 JSON 스키마(--json-schema)와 응답기가 다시 검사할 Pydantic 모델을 만든다.

CLI 가 스키마로 한 번 검사하고(StructuredOutput 도구), 응답기가 Pydantic 으로 한 번 더 검사한다.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# 모델이 쓸 수 있는 도구 7개(MCP 이름). 서버 → 도구
SERVER_TOOLS: dict[str, tuple[str, ...]] = {
    "mw-prometheus": ("prom_query", "prom_list_templates"),
    "mw-loki": ("loki_search",),
    "mw-k8s": ("k8s_get", "k8s_describe", "k8s_logs", "k8s_events"),
}
TOOLS: tuple[str, ...] = tuple(tool for tools in SERVER_TOOLS.values() for tool in tools)
TOOL_IDS: tuple[str, ...] = tuple(f"mcp__{server}__{tool}" for server, tools in SERVER_TOOLS.items() for tool in tools)
# 근거의 출처는 도구가 정한다(모델이 적은 source 는 이것으로 덮어쓴다)
SOURCE_OF_SERVER = {"mw-prometheus": "metric", "mw-loki": "log", "mw-k8s": "k8s"}
SOURCE_OF_TOOL = {tool: SOURCE_OF_SERVER[server] for server, tools in SERVER_TOOLS.items() for tool in tools}

SOURCES = ("metric", "log", "k8s")
CONFIDENCE = ("높음", "보통", "낮음")
STATUS = ("ongoing", "recovered", "not_reproduced", "unknown")
NO_RUNBOOK = "none"

SUMMARY_MAX = 300
CAUSE_MAX = 200
QUOTE_MAX = 300
ARGS_MAX = 200
AT_MAX = 40
NOT_CHECKED_ITEM_MAX = 200
MAX_HYPOTHESES = 3
MAX_EVIDENCE = 4
MAX_NOT_CHECKED = 5


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal[SOURCES]  # type: ignore[valid-type]
    tool: Literal[TOOLS]  # type: ignore[valid-type]
    args: str = Field(max_length=ARGS_MAX)
    quote: str = Field(min_length=1, max_length=QUOTE_MAX)
    at: str = Field(max_length=AT_MAX)


class Hypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cause: str = Field(min_length=1, max_length=CAUSE_MAX)
    confidence: Literal[CONFIDENCE]  # type: ignore[valid-type]
    evidence: list[Evidence] = Field(min_length=1, max_length=MAX_EVIDENCE)


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=1, max_length=SUMMARY_MAX)
    status_now: Literal[STATUS]  # type: ignore[valid-type]
    # 0 개를 허용한다: 근거가 없으면 후보를 지어내지 않게(카드 L115 '근거가 없는 원인 후보는 버려')
    hypotheses: list[Hypothesis] = Field(max_length=MAX_HYPOTHESES)
    runbook: str = Field(max_length=60)
    not_checked: list[Annotated[str, Field(max_length=NOT_CHECKED_ITEM_MAX)]] = Field(max_length=MAX_NOT_CHECKED)


def _string(max_length: int, min_length: int = 0) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "string", "maxLength": max_length}
    if min_length:
        schema["minLength"] = min_length
    return schema


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}


def json_schema(alerts: tuple[str, ...]) -> dict[str, Any]:
    """claude -p --json-schema 에 줄 스키마. $ref 없이 펼친다(CLI 가 $ref 를 어떻게 다루는지 확인하지 않았다)."""
    evidence = _object(
        {
            "source": {"type": "string", "enum": list(SOURCES)},
            "tool": {"type": "string", "enum": list(TOOLS)},
            "args": _string(ARGS_MAX),
            "quote": _string(QUOTE_MAX, 1),
            "at": _string(AT_MAX),
        }
    )
    hypothesis = _object(
        {
            "cause": _string(CAUSE_MAX, 1),
            "confidence": {"type": "string", "enum": list(CONFIDENCE)},
            "evidence": {"type": "array", "minItems": 1, "maxItems": MAX_EVIDENCE, "items": evidence},
        }
    )
    return _object(
        {
            "summary": _string(SUMMARY_MAX, 1),
            "status_now": {"type": "string", "enum": list(STATUS)},
            "hypotheses": {"type": "array", "maxItems": MAX_HYPOTHESES, "items": hypothesis},
            "runbook": {"type": "string", "enum": [*alerts, NO_RUNBOOK]},
            "not_checked": {"type": "array", "maxItems": MAX_NOT_CHECKED, "items": _string(NOT_CHECKED_ITEM_MAX)},
        }
    )
