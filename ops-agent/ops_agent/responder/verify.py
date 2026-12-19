"""근거 대조: 보고의 인용이 이번 조사에서 실제로 부른 도구의 결과에 있는지 본다. 없으면 버린다.

- 근거의 tool 이 이번에 (오류 없이) 불린 도구가 아니면 버린다.
- quote 가 그 도구 결과 안의 글이 아니면 버린다. 공백은 하나로 줄여 비교하고, 결과 JSON 의 문자열 값(이스케이프를 푼 글)과 원문 둘 다 본다.
- 근거가 0 개가 된 원인 후보는 버린다. 후보가 0 개면 Slack 에 '근거 있는 원인 후보 없음'.
- 공백을 줄인 quote 가 MIN_QUOTE 글자보다 짧으면 버린다('0', 'ok' 처럼 어디에나 있는 글은 근거가 아니다).
- 근거의 source 는 도구로 정한다(모델이 적은 값을 덮어쓴다).
- 사람이 고칠 설정(manual_fix)은 그 이름이 도구 결과에 있고 살아남은 원인 후보가 있을 때만 남긴다(없는 설정을 지어내지 않게).
- runbook 이 이번 묶음의 알람 이름이 아니면 첫 알람 이름으로 바꾸고 표시한다.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from ops_agent.responder.schema import SOURCE_OF_TOOL, Evidence, Hypothesis, ManualFix, Report

MIN_QUOTE = 6


@dataclass(frozen=True)
class ToolCall:
    tool: str  # 짧은 이름(prom_query 등)
    arguments: dict[str, Any]
    text: str  # 도구가 돌려준 글(원문)
    is_error: bool = False


@dataclass(frozen=True)
class Verified:
    report: Report
    dropped_evidence: int
    dropped_hypotheses: int
    runbook_corrected: bool
    kept_numbers: tuple[int, ...] = ()  # 살아남은 후보의 원래 번호(1부터). 제안 조치가 가리킬 수 있는 번호


def _norm(text: str) -> str:
    return " ".join(text.split())


def _leaves(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    elif value is not None:
        yield json.dumps(value)


def haystack(text: str) -> str:
    """원문과, JSON 이면 그 안의 문자열 값들을 이어 붙인 글(공백 정규화)."""
    parts = [text]
    try:
        parts.extend(_leaves(json.loads(text)))
    except (json.JSONDecodeError, TypeError):
        pass
    return "\n".join(_norm(part) for part in parts)


def verify(report: Report, calls: list[ToolCall], alert_names: tuple[str, ...]) -> Verified:
    found: dict[str, str] = {}
    for call in calls:
        if not call.is_error:
            found[call.tool] = found.get(call.tool, "") + "\n" + haystack(call.text)
    dropped_evidence = dropped_hypotheses = 0
    kept: list[Hypothesis] = []
    kept_numbers: list[int] = []
    for number, hypothesis in enumerate(report.hypotheses, 1):
        evidence: list[Evidence] = []
        for item in hypothesis.evidence:
            quote = _norm(item.quote)
            if item.tool in found and len(quote) >= MIN_QUOTE and quote in found[item.tool]:
                evidence.append(item.model_copy(update={"source": SOURCE_OF_TOOL[item.tool]}))
            else:
                dropped_evidence += 1
        if evidence:
            kept.append(hypothesis.model_copy(update={"evidence": evidence}))
            kept_numbers.append(number)
        else:
            dropped_hypotheses += 1
    setting = _norm(report.manual_fix.setting)
    known = bool(kept) and len(setting) >= MIN_QUOTE and any(setting in text for text in found.values())
    manual_fix = report.manual_fix if known and report.manual_fix.fix.strip() else ManualFix()
    corrected = report.runbook not in alert_names
    runbook = alert_names[0] if corrected else report.runbook
    return Verified(
        report=report.model_copy(update={"hypotheses": kept, "runbook": runbook, "manual_fix": manual_fix}),
        dropped_evidence=dropped_evidence,
        dropped_hypotheses=dropped_hypotheses,
        runbook_corrected=corrected,
        kept_numbers=tuple(kept_numbers),
    )
