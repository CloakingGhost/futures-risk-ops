"""근거 대조: 보고의 인용이 이번 조사에서 실제로 부른 도구의 결과에 있는지 본다. 없으면 버린다.

- 근거의 tool 이 이번에 (오류 없이) 불린 도구가 아니면 버린다.
- quote 가 그 도구 결과 안의 글이 아니면 버린다. 공백은 하나로 줄여 비교하고, 결과 JSON 의 문자열 값(이스케이프를 푼 글)과 원문 둘 다 본다.
- 근거가 0 개가 된 원인 후보는 버린다. 후보가 0 개면 Slack 에 '근거 있는 원인 후보 없음'.
- 공백을 줄인 quote 가 MIN_QUOTE 글자보다 짧으면 버린다('0', 'ok' 처럼 어디에나 있는 글은 근거가 아니다).
- 근거의 source 는 도구로 정한다(모델이 적은 값을 덮어쓴다).
- 사람이 고칠 설정(manual_fix)은 그 이름이 도구 결과에 있고 살아남은 원인 후보가 있을 때만 남긴다(없는 설정을 지어내지 않게).
- 설정값은 보고에 남기지 않는다(2026-12-19 사용자 결정). 원인을 찾을 때만 쓰고, 근거 대조가 끝난 뒤 가린다. 변수 이름은 남는다.
- runbook 이 이번 묶음의 알람 이름이 아니면 첫 알람 이름으로 바꾸고 표시한다.
"""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from ops_agent.redact import MASK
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


_ENV_LINE = re.compile(r"^([A-Z][A-Z0-9_]{2,}):[ \t]+(\S.*)$")  # kubectl describe 의 Environment 한 줄
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*(?::[a-z]+)?://[^\s\"'<>,)]+")
_WORD = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.\-]*[A-Za-z0-9])?")
_SPRING_VALUE = re.compile(r"(\bValue:[ \t]*)(\"[^\"]*\"|\S+)")  # 스프링의 형식 오류 안내


def _environment(calls: list[ToolCall]) -> dict[str, str]:
    lines = (line for c in calls if c.tool == "k8s_describe" and not c.is_error for line in (c.text + "\n" + haystack(c.text)).splitlines())
    found = (match for line in lines if (match := _ENV_LINE.match(line.strip())))
    return {m.group(1): m.group(2) for m in found if not m.group(2).startswith("<")}  # '<set to the key ...' 는 Secret 참조


def _hide_values(report: Report, calls: list[ToolCall]) -> Report:
    """설정값을 가린다: 이름 옆의 값, 주소 모양 전부, 환경변수 주소 속 호스트 이름, 고칠 설정의 값."""
    env = _environment(calls)
    words = {m.group(1) for value in env.values() if (m := re.search(r"://(?:[^/@\s]*@)?([^/:\s]+)", value))}
    words.add(env.get(report.manual_fix.setting, ""))
    words = {word for word in words if len(word) >= 3}

    def hide(text: str) -> str:
        for name in env:
            text = re.sub(rf"(\b{name}\b[\"']?[ \t]*[:=][ \t]*)" + re.escape(env[name]), lambda m: m.group(1) + MASK, text)
        text = _SPRING_VALUE.sub(lambda m: m.group(1) + MASK, _URL.sub(MASK, text))
        for word in sorted(words, key=len, reverse=True):
            text = re.sub(r"(?<![A-Za-z0-9_.\-])" + re.escape(word) + r"(?![A-Za-z0-9_\-])", MASK, text)
        # 오타의 정답으로 짐작한 이름도 값이다. 한두 글자만 다른 낱말까지 가린다
        return _WORD.sub(lambda m: MASK if any(difflib.SequenceMatcher(None, m.group(), w).ratio() >= 0.9 for w in words) else m.group(), text)

    def clean(value: Any) -> Any:
        if isinstance(value, str):
            return hide(value)
        if isinstance(value, list):
            return [clean(item) for item in value]
        return value

    hypotheses = [
        h.model_copy(update={"cause": hide(h.cause), "evidence": [e.model_copy(update={"quote": hide(e.quote), "args": hide(e.args)}) for e in h.evidence]})
        for h in report.hypotheses
    ]
    return report.model_copy(update={
        "summary": hide(report.summary), "not_checked": clean(report.not_checked), "hypotheses": hypotheses,
        "manual_fix": report.manual_fix.model_copy(update={"fix": hide(report.manual_fix.fix)}),
        "proposed_action": report.proposed_action.model_copy(update={"why": hide(report.proposed_action.why)}),
    })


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
        report=_hide_values(report.model_copy(update={"hypotheses": kept, "runbook": runbook, "manual_fix": manual_fix}), calls),
        dropped_evidence=dropped_evidence,
        dropped_hypotheses=dropped_hypotheses,
        runbook_corrected=corrected,
        kept_numbers=tuple(kept_numbers),
    )
