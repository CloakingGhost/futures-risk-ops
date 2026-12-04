"""Slack 메시지: 머리, 이스케이프, 가림, 길이, 웹훅 취급. 값은 모두 합성이고 웹훅 모양을 쓰지 않는다(gitleaks)."""

from __future__ import annotations

import io
import urllib.error
from datetime import datetime, timezone

import pytest

from ops_agent.responder import schema, slack
from ops_agent.responder.poll import Alert
from ops_agent.responder.verify import Verified

BASE = "https://github.com/CloakingGhost/futures-risk-ops/blob/main/docs/runbooks/"
START = datetime(2026, 12, 5, 7, 10, 3, tzinfo=timezone.utc)
ALERT = Alert("CollectorNoTradeInSession", "fp", START, labels={"alertname": "CollectorNoTradeInSession"})
DRILL = Alert("DbConnectionsHigh", "fp2", START, labels={"alertname": "DbConnectionsHigh", "job": "drill"})
# 웹훅 주소 대신 쓰는 가짜 값. 웹훅 모양이 아니다
FAKE_ENDPOINT = "https://example.invalid/synthetic-endpoint"


def verified(cause: str = "합성 원인", quote: str = '"status":"subscribed_but_silent"', **report) -> Verified:
    data = {
        "summary": "합성 요약",
        "status_now": "ongoing",
        "hypotheses": [
            {
                "cause": cause,
                "confidence": "보통",
                "evidence": [{"source": "metric", "tool": "prom_query", "args": "received_volume", "quote": quote, "at": "16:09"}],
            }
        ],
        "runbook": "CollectorNoTradeInSession",
        "not_checked": ["합성: 디스크는 도구로 볼 수 없음"],
    }
    data.update(report)
    return Verified(schema.Report.model_validate(data), 0, 0, False)


def test_first_line_is_added_by_the_responder_with_kst_start_time():
    text = slack.format_report((ALERT,), verified(), BASE)
    assert text.splitlines()[0] == "[AI 분석] CollectorNoTradeInSession 12-05 16:10:03 KST"
    assert f"<{BASE}CollectorNoTradeInSession.md|CollectorNoTradeInSession>" in text
    assert text.endswith(slack.FOOTER)
    assert "> [metric] prom_query received_volume 16:09: \"status\":\"subscribed_but_silent\"" in text


def test_drill_alert_is_marked_as_a_test():
    assert slack.format_report((ALERT, DRILL), verified(), BASE).startswith(
        "[AI 분석] [시험] CollectorNoTradeInSession, DbConnectionsHigh "
    )


@pytest.mark.parametrize(
    "injected",
    ["<!channel> 지금 확인", "<https://evil.example|런북>", "a & b <@U123>", "@here 모두 보세요"],
)
def test_model_text_cannot_ping_everyone_or_insert_links(injected):
    text = slack.format_report((ALERT,), verified(cause=injected, summary=injected), BASE)
    body = text.split("\n*런북*")[0]
    assert "<" not in body and ">" not in body.replace("\n> ", "\n")  # 인용 블록 표시만 남는다
    assert "@here" not in text and "<!channel>" not in text
    assert "&lt;" in body or "&amp;" in body or "@​here" in body


def test_secret_looking_text_is_masked_again_before_sending():
    text = slack.format_report(
        (ALERT,), verified(cause="token=abcDEF123456 계좌 12345678-01", quote="KIS_APP_SECRET=Zx9Yw8Vu7Ts6"), BASE
    )
    assert "abcDEF123456" not in text and "12345678-01" not in text and "Zx9Yw8Vu7Ts6" not in text
    assert "&lt;가림&gt;" in text


def test_no_hypothesis_says_so():
    assert "근거 있는 원인 후보 없음" in slack.format_report((ALERT,), verified(hypotheses=[]), BASE)


def test_message_is_at_most_3000_characters_and_keeps_the_runbook_and_footer():
    many = [
        {
            "cause": "합" * 200,
            "confidence": "낮음",
            "evidence": [
                {"source": "log", "tool": "loki_search", "args": "a" * 200, "quote": "q" * 300, "at": "x" * 40}
            ]
            * 4,
        }
    ] * 3
    text = slack.format_report((ALERT,), verified(hypotheses=many, not_checked=["n" * 200] * 5), BASE)
    assert len(text) <= slack.MAX_CHARS
    assert "…(잘림)" in text and text.endswith(slack.FOOTER) and "*런북*" in text


def test_dropped_evidence_and_corrected_runbook_are_shown():
    checked = Verified(verified().report, 2, 1, True)
    text = slack.format_report((ALERT,), checked, BASE)
    assert "버린 근거 2개, 버린 후보 1개" in text and "알람 이름으로 바꿈" in text


@pytest.mark.parametrize(
    ("kind", "reason", "expected"),
    [
        ("limit", "", "AI 조사 실패(한도)"),
        ("cap_hour", "", "AI 조사 생략(상한: 시간당 조사 수)"),
        ("late", "", "늦어서"),
        ("queue", "", "대기 초과"),
        ("failed", "timeout", "AI 분석 실패: timeout"),
    ],
)
def test_notice_is_one_line_with_the_runbook(kind, reason, expected):
    text = slack.format_notice((ALERT,), kind, BASE, reason)
    assert "\n" not in text and expected in text and text.startswith("[AI 분석] ")
    assert f"{BASE}CollectorNoTradeInSession.md" in text


def test_missing_webhook_fails_without_showing_any_value():
    with pytest.raises(slack.SlackError, match="SLACK_AI_WEBHOOK is not set"):
        slack.read_webhook({})
    with pytest.raises(slack.SlackError) as error:
        slack.read_webhook({"SLACK_AI_WEBHOOK": "http://plain.invalid/abc"})
    assert "plain.invalid" not in str(error.value)
    assert slack.read_webhook({"SLACK_AI_WEBHOOK": FAKE_ENDPOINT}) == FAKE_ENDPOINT


class Answer(io.BytesIO):
    status = 200


def test_post_sends_json_text():
    seen = {}

    def opener(request, timeout):
        seen.update(url=request.full_url, body=request.data, timeout=timeout, type=request.get_header("Content-type"))
        return Answer(b"ok")

    slack.post(FAKE_ENDPOINT, "[AI 분석] 합성", opener=opener)
    assert seen["body"] == '{"text": "[AI \\ubd84\\uc11d] \\ud569\\uc131"}'.encode()
    assert seen["type"] == "application/json" and seen["timeout"] == slack.POST_TIMEOUT


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.HTTPError(FAKE_ENDPOINT, 404, "no_service", {}, None),
        urllib.error.URLError(OSError(f"cannot reach {FAKE_ENDPOINT}")),
    ],
)
def test_post_failure_never_shows_the_address(error):
    def opener(request, timeout):
        raise error

    with pytest.raises(slack.SlackError) as raised:
        slack.post(FAKE_ENDPOINT, "x", opener=opener)
    assert "example.invalid" not in str(raised.value)
