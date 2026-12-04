"""보고 스키마와 근거 대조. 보고·도구 결과는 합성값이다."""

from __future__ import annotations

import copy
from typing import get_args

import pytest
from pydantic import ValidationError

from ops_agent.responder import schema
from ops_agent.responder.config import load
from ops_agent.responder.verify import ToolCall, verify

ALERTS = ("CollectorNoTradeInSession",)
PROM = '{"source":"prometheus","data":{"rows":[{"end":"12-05 16:09:00","received":0,"status":"subscribed_but_silent"}]}}'
LOKI = '{"untrusted_text":["16:08:30  WARN 1 --- [collector] StallWatch : no message for 60s \\"quoted\\""]}'

GOOD = {
    "summary": "합성 요약",
    "status_now": "ongoing",
    "hypotheses": [
        {
            "cause": "합성 원인",
            "confidence": "보통",
            "evidence": [
                {"source": "metric", "tool": "prom_query", "args": "", "quote": '"status":"subscribed_but_silent"', "at": ""},
            ],
        }
    ],
    "runbook": "CollectorNoTradeInSession",
    "not_checked": [],
}


def report(**changes):
    data = copy.deepcopy(GOOD)
    data.update(changes)
    return schema.Report.model_validate(data)


def evidence(tool: str, quote: str, source: str = "metric") -> dict:
    return {"source": source, "tool": tool, "args": "", "quote": quote, "at": ""}


CALLS = [ToolCall("prom_query", {}, PROM), ToolCall("loki_search", {}, LOKI)]


# ---- 스키마 ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"summary": ""},
        {"summary": "x" * 301},
        {"status_now": "maybe"},
        {"hypotheses": [copy.deepcopy(GOOD["hypotheses"][0])] * 4},
        {"not_checked": ["x"] * 6},
        {"not_checked": ["x" * 201]},
        {"extra": 1},
    ],
)
def test_report_outside_the_schema_is_rejected(change):
    with pytest.raises(ValidationError):
        report(**change)


@pytest.mark.parametrize(
    "bad",
    [
        {"tool": "Bash"},
        {"quote": ""},
        {"quote": "x" * 301},
        {"source": "slack"},
        {"extra": "x"},
    ],
)
def test_evidence_outside_the_schema_is_rejected(bad):
    hypothesis = copy.deepcopy(GOOD["hypotheses"][0])
    hypothesis["evidence"][0].update(bad)
    with pytest.raises(ValidationError):
        report(hypotheses=[hypothesis])


def test_hypothesis_needs_evidence_and_a_known_confidence():
    for bad in ({"evidence": []}, {"confidence": "아마"}):
        hypothesis = {**copy.deepcopy(GOOD["hypotheses"][0]), **bad}
        with pytest.raises(ValidationError):
            report(hypotheses=[hypothesis])


def test_no_hypothesis_is_allowed_so_the_model_need_not_invent_one():
    assert report(hypotheses=[]).hypotheses == []


def test_cli_schema_and_pydantic_model_use_the_same_choices():
    cfg = load()
    built = schema.json_schema(cfg.alerts)
    props = built["properties"]
    hypothesis = props["hypotheses"]["items"]["properties"]
    item = hypothesis["evidence"]["items"]["properties"]
    assert props["status_now"]["enum"] == list(get_args(schema.Report.model_fields["status_now"].annotation))
    assert hypothesis["confidence"]["enum"] == list(schema.CONFIDENCE)
    assert item["tool"]["enum"] == list(schema.TOOLS)
    assert item["source"]["enum"] == list(schema.SOURCES)
    assert props["runbook"]["enum"] == [*cfg.alerts, "none"]
    assert set(built["required"]) == set(schema.Report.model_fields)
    assert set(hypothesis) == set(schema.Hypothesis.model_fields)
    assert set(item) == set(schema.Evidence.model_fields)
    # 모든 객체가 모르는 칸을 막는다
    assert built["additionalProperties"] is False
    assert props["hypotheses"]["items"]["additionalProperties"] is False
    assert hypothesis["evidence"]["items"]["additionalProperties"] is False
    assert "$ref" not in str(built)


# ---- 근거 대조 -------------------------------------------------------------------------------------


def test_quote_found_in_the_called_tool_result_is_kept():
    checked = verify(report(), CALLS, ALERTS)
    assert checked.dropped_evidence == 0 and len(checked.report.hypotheses) == 1


def test_quote_is_matched_with_whitespace_squeezed_and_json_unescaped():
    hypothesis = {
        **copy.deepcopy(GOOD["hypotheses"][0]),
        "evidence": [evidence("loki_search", 'no message    for 60s "quoted"', source="k8s")],
    }
    checked = verify(report(hypotheses=[hypothesis]), CALLS, ALERTS)
    assert checked.dropped_evidence == 0
    assert checked.report.hypotheses[0].evidence[0].source == "log"  # 출처는 도구로 정한다


@pytest.mark.parametrize(
    "item",
    [
        evidence("prom_query", "reconnects 42 times"),  # 결과에 없는 글
        evidence("k8s_events", "subscribed_but_silent"),  # 부르지 않은 도구
        evidence("loki_search", '"status":"subscribed_but_silent"'),  # 다른 도구의 결과에만 있다
        evidence("prom_query", "0"),  # 너무 짧아 어디에나 있다
    ],
)
def test_evidence_not_backed_by_a_tool_result_is_dropped(item):
    hypotheses = [
        copy.deepcopy(GOOD["hypotheses"][0]),
        {"cause": "합성 지어낸 원인", "confidence": "높음", "evidence": [item]},
    ]
    checked = verify(report(hypotheses=hypotheses), CALLS, ALERTS)
    assert (checked.dropped_evidence, checked.dropped_hypotheses) == (1, 1)
    assert [h.cause for h in checked.report.hypotheses] == ["합성 원인"]


def test_failed_tool_call_is_not_evidence():
    calls = [ToolCall("prom_query", {}, PROM, is_error=True)]
    checked = verify(report(), calls, ALERTS)
    assert checked.report.hypotheses == [] and checked.dropped_hypotheses == 1


def test_runbook_outside_this_batch_is_replaced_with_the_alert_name():
    checked = verify(report(runbook="DbConnectionsHigh"), CALLS, ALERTS)
    assert checked.report.runbook == "CollectorNoTradeInSession" and checked.runbook_corrected
    assert verify(report(runbook="none"), CALLS, ALERTS).runbook_corrected
    assert not verify(report(), CALLS, ALERTS).runbook_corrected
