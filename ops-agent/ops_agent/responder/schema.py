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
# 원인이 어디에 있나(U7 M3): 내 서비스·PC·클러스터 안 / PC 밖(KIS·회선·시장) / 장애가 아님(예: 시장 매매 중단) / 모름
ORIGINS = ("internal", "external", "not_incident", "unknown")
MAX_RUNBOOK_STEP = 9  # 런북 '조치' 절 번호(1부터). 0 = 모름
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
WHY_MAX = 200
SETTING_MAX = 80
FIX_MAX = 300

# 제안 조치(U5). 모델은 이 다섯 중 하나만 고를 수 있다. 실행은 사람이 승인해야 하고, 응답기·실행기가 다시 거른다.
# 값 → (조치, 대상). 'none' 은 제안 없음
PROPOSALS: dict[str, tuple[str, str] | None] = {
    "none": None,
    "restart_risk": ("restart", "risk"),
    "restart_collector": ("restart", "collector"),
    "stop_collector": ("stop", "collector"),
    "start_collector": ("start", "collector"),
}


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


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[tuple(PROPOSALS)]  # type: ignore[valid-type]
    # 근거가 되는 원인 후보 번호(1부터). 0 은 없음. 근거가 살아남은 후보를 가리켜야 제안이 남는다
    hypothesis: int = Field(ge=0, le=MAX_HYPOTHESES)
    why: str = Field(max_length=WHY_MAX)


class ManualFix(BaseModel):
    """설정이 원인일 때 사람이 고칠 곳(2026-12-19). setting 은 환경변수·설정 이름 하나, fix 는 무엇이 잘못됐고 어떻게 확인해 고칠지. 없으면 둘 다 빈 글."""

    model_config = ConfigDict(extra="forbid")
    setting: str = Field(default="", max_length=SETTING_MAX)
    fix: str = Field(default="", max_length=FIX_MAX)


def _no_proposal() -> ProposedAction:
    return ProposedAction(action="none", hypothesis=0, why="")


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=1, max_length=SUMMARY_MAX)
    status_now: Literal[STATUS]  # type: ignore[valid-type]
    # 0 개를 허용한다: 근거가 없으면 후보를 지어내지 않게(카드 L115 '근거가 없는 원인 후보는 버려')
    hypotheses: list[Hypothesis] = Field(max_length=MAX_HYPOTHESES)
    runbook: str = Field(max_length=60)
    not_checked: list[Annotated[str, Field(max_length=NOT_CHECKED_ITEM_MAX)]] = Field(max_length=MAX_NOT_CHECKED)
    # CLI 스키마에서는 필수다. 여기 기본값은 U5 전 형식의 보고(시험 자료)를 읽으려는 것
    proposed_action: ProposedAction = Field(default_factory=_no_proposal)
    # U7 M3. CLI 스키마에서는 필수, 기본값은 U7 전 형식의 보고를 읽으려는 것
    origin: Literal[ORIGINS] = "unknown"  # type: ignore[valid-type]
    runbook_step: int = Field(default=0, ge=0, le=MAX_RUNBOOK_STEP)
    manual_fix: ManualFix = Field(default_factory=ManualFix)  # CLI 스키마에서는 필수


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
            "proposed_action": _object(
                {
                    "action": {"type": "string", "enum": list(PROPOSALS)},
                    "hypothesis": {"type": "integer", "minimum": 0, "maximum": MAX_HYPOTHESES},
                    "why": _string(WHY_MAX),
                }
            ),
            "origin": {"type": "string", "enum": list(ORIGINS)},
            "runbook_step": {"type": "integer", "minimum": 0, "maximum": MAX_RUNBOOK_STEP},
            "manual_fix": _object({"setting": _string(SETTING_MAX), "fix": _string(FIX_MAX)}),
        }
    )
