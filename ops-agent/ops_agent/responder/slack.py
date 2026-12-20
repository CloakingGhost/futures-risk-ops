"""Slack 메시지 만들기와 보내기(incoming webhook). 첫 줄 '[AI 분석]' 은 모델이 아니라 여기서 붙인다.

모델이 쓴 글은 모두 (1) 다시 가리고(redact) (2) mrkdwn 특수문자 & < > 를 이스케이프하고 (3) @channel 같은 단체 호출을 끊은 뒤 넣는다.
그래서 '<!channel>' 이나 '<http://…|…>' 링크를 모델·로그가 끼워 넣을 수 없다. 링크는 런북 하나뿐이고 응답기가 만든다.
웹훅 주소는 환경변수 SLACK_AI_WEBHOOK 에서만 읽고 출력·기록하지 않는다.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime

from ops_agent.common import CONTROL_CHARS, KST
from ops_agent.redact import redact
from ops_agent.responder.poll import Alert
from ops_agent.responder.schema import NO_RUNBOOK
from ops_agent.responder.verify import Verified

WEBHOOK_VAR = "SLACK_AI_WEBHOOK"
MAX_CHARS = 3000
POST_TIMEOUT = 10
FOOTER = "_AI 가 만든 분석이다. 조치 전에 사람이 확인한다. 기준은 런북이다._"
STATUS_KO = {"ongoing": "계속됨", "recovered": "회복됨", "not_reproduced": "재현 안 됨", "unknown": "모름"}
ORIGIN_KO = {"internal": "내부(내 서비스·PC·클러스터)", "external": "외부(KIS·회선·시장)", "not_incident": "장애 아님", "unknown": "모름"}
NOTICE_KO = {
    "cap_hour": "AI 조사 생략(상한: 시간당 조사 수)",
    "cap_day": "AI 조사 생략(상한: 하루 조사 수)",
    "late": "AI 조사 생략(늦어서: 처음 본 때가 시작 뒤 30분을 넘음)",
    "queue": "AI 조사 생략(대기 초과)",
    "limit": "AI 조사 실패(한도)",
}
_BROADCAST = re.compile(r"@(channel|here|everyone)", re.IGNORECASE)


class SlackError(RuntimeError):
    """Slack 에 보내지 못했다. 메시지에 웹훅 주소를 넣지 않는다."""


def read_webhook(environ: dict[str, str] | os._Environ[str] = os.environ) -> str:
    """없거나 https 가 아니면 시작 단계에서 실패한다. 오류에 값(일부도)을 넣지 않는다."""
    value = environ.get(WEBHOOK_VAR, "").strip()
    if not value:
        raise SlackError(f"{WEBHOOK_VAR} is not set (put it in the environment; there is no default)")
    if not value.startswith("https://"):
        raise SlackError(f"{WEBHOOK_VAR} must be an https URL")
    return value


def escape(text: str) -> str:
    """모델·알람에서 온 글 한 조각: 가림 → 제어 문자 → mrkdwn 이스케이프 → 단체 호출 끊기."""
    text = CONTROL_CHARS.sub(" ", redact(text))
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _BROADCAST.sub(lambda m: "@​" + m.group(1), text)


def kst(moment: datetime) -> str:
    return moment.astimezone(KST).strftime("%m-%d %H:%M:%S KST")


def header(alerts: tuple[Alert, ...]) -> str:
    names = ", ".join(dict.fromkeys(alert.name for alert in alerts))
    drill = " [시험]" if any(alert.drill for alert in alerts) else ""
    return f"[AI 분석]{drill} {escape(names)} {kst(min(alert.starts_at for alert in alerts))}"


def runbook_link(base: str, name: str) -> str:
    """응답기가 만드는 유일한 링크. 이름은 설정의 알람 이름(영문)이라 이스케이프가 필요 없지만 그래도 거른다."""
    if name == NO_RUNBOOK or not re.fullmatch(r"[A-Za-z0-9]+", name):
        return "없음"
    return f"<{base}{name}.md|{name}>"


def _fit(head: str, body: list[str], tail: list[str]) -> str:
    """전체 MAX_CHARS 안으로. 넘으면 본문 뒤쪽 줄부터 빼고 '…(잘림)' 을 붙인다. 머리(첫 줄)·꼬리(런북·안내)는 남긴다."""
    lines = list(body)
    cut = False

    def joined() -> str:
        return "\n".join([head, *lines, *(["…(잘림)"] if cut else []), *tail])

    while lines and len(joined()) > MAX_CHARS:
        lines.pop()
        cut = True
    return joined()[:MAX_CHARS]


def format_report(alerts: tuple[Alert, ...], verified: Verified, runbook_base: str, proposal: str = "") -> str:
    """proposal 은 propose.line() 이 만든 '제안 조치' 줄(응답기가 만든 글, 모델 글은 그 안에서 이스케이프됨)."""
    report = verified.report
    body = [
        f"*요약* {escape(report.summary)}",
        f"*지금 상태* {STATUS_KO.get(report.status_now, '모름')}",
        f"*구분* {ORIGIN_KO.get(report.origin, '모름')}",
    ]
    if report.hypotheses:
        body.append("*원인 후보*")
        for index, hypothesis in enumerate(report.hypotheses, 1):
            body.append(f"{index}. {escape(hypothesis.cause)} (확신도 {hypothesis.confidence})")
            for item in hypothesis.evidence:
                where = escape(f"{item.tool} {item.args}".strip())
                at = f" {escape(item.at)}" if item.at else ""
                body.append(f"> [{item.source}] {where}{at}: {escape(' '.join(item.quote.split()))}")
    else:
        body.append("*원인 후보* 근거 있는 원인 후보 없음")
    if verified.dropped_evidence:
        body.append(f"_결과와 맞지 않아 버린 근거 {verified.dropped_evidence}개, 버린 후보 {verified.dropped_hypotheses}개_")
    if report.not_checked:
        body.append("*확인하지 못한 것*")
        body.extend(f"• {escape(item)}" for item in report.not_checked)
    runbook = f"*런북* {runbook_link(runbook_base, report.runbook)}"
    if report.runbook_step:
        runbook += f" 조치 {report.runbook_step}"
    if verified.runbook_corrected:
        runbook += " _(모델이 고른 런북이 알람과 달라 알람 이름으로 바꿈)_"
    fix = report.manual_fix
    guide = [f"*사람이 고칠 것* {escape(fix.setting)}: {escape(' '.join(fix.fix.split()))}"] if fix.setting else []
    return _fit(header(alerts), body, [*guide, *([proposal] if proposal else []), runbook, FOOTER])


def format_notice(alerts: tuple[Alert, ...], kind: str, runbook_base: str, reason: str = "") -> str:
    """조사하지 않았거나 실패했을 때의 한 줄. kind 는 NOTICE_KO 의 키 또는 'failed'."""
    if kind == "failed":
        what = f"AI 분석 실패: {escape(reason or 'error')}"
    else:
        what = NOTICE_KO[kind]
    links = ", ".join(runbook_link(runbook_base, name) for name in dict.fromkeys(a.name for a in alerts))
    return f"{header(alerts)} — {what}. 런북: {links}"[:MAX_CHARS]


Opener = Callable[..., object]


def post(webhook: str, text: str, *, opener: Opener = urllib.request.urlopen) -> None:
    payload = json.dumps({"text": text}).encode("utf-8")
    request = urllib.request.Request(webhook, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with opener(request, timeout=POST_TIMEOUT) as answer:  # type: ignore[attr-defined]
            status = getattr(answer, "status", 200)
    except urllib.error.HTTPError as error:
        raise SlackError(f"slack answered HTTP {error.code}") from None
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise SlackError(f"slack post failed: {type(reason).__name__}") from None
    if status != 200:
        raise SlackError(f"slack answered HTTP {status}")
