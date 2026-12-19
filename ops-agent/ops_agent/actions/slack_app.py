"""Slack 승인 경로(U5 PR-B). 받기는 Socket Mode(PC 가 밖으로 여는 웹소켓, 들어오는 포트 없음), 보내기는 Web API.

환경변수(값은 .env 에 두고 래퍼가 이 네 줄만 넘긴다. 출력·기록하지 않는다):
  SLACK_APP_TOKEN          앱 수준 토큰(connections:write). Socket Mode 연결용
  SLACK_BOT_TOKEN          봇 토큰(chat:write). 승인 메시지 게시·고치기용
  SLACK_APPROVALS_CHANNEL  승인 채널 ID. 이 채널에서 온 클릭만 인정
  SLACK_MEMBER_ID          승인자 멤버 ID. 이 사람의 클릭만 인정
앱 토큰 회전을 켠 앱이면 SLACK_APP_REFRESH_TOKEN·SLACK_CLIENT_ID·SLACK_CLIENT_SECRET 도 넘긴다(slack_token.py).

slack-check 는 연결 확인용이다(U5 S1(b)): 합성 메시지 1건에 버튼 2개를 달아 올리고, 클릭 1회를 받아
필요한 값(user·channel·message ts·메시지를 올린 봇·버튼 값)이 오는지 보고, 메시지를 결과 줄로 고친다. 클러스터는 건드리지 않는다.
"""

from __future__ import annotations

import logging
import os
import queue
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from ops_agent.actions.service import Approver

log = logging.getLogger("ops_agent.actions")

APP_TOKEN_VAR = "SLACK_APP_TOKEN"
BOT_TOKEN_VAR = "SLACK_BOT_TOKEN"
CHANNEL_VAR = "SLACK_APPROVALS_CHANNEL"
MEMBER_VAR = "SLACK_MEMBER_ID"
_SHAPES = {
    APP_TOKEN_VAR: re.compile(r"(xoxe\.)?xapp-[A-Za-z0-9-]+"),  # 새 형식은 앞에 xoxe. 가 붙는다
    BOT_TOKEN_VAR: re.compile(r"xoxb-[A-Za-z0-9-]+"),
    CHANNEL_VAR: re.compile(r"[CG][A-Z0-9]{6,}"),
    MEMBER_VAR: re.compile(r"[UW][A-Z0-9]{6,}"),
}
CHECK_TEXT = "[시험] 승인 버튼 확인"
CHECK_VALUES = frozenset({"check:approve", "check:reject"})
_ID = re.compile(r"[A-Z0-9]{6,}")


class SlackSetupError(RuntimeError):
    """Slack 설정이 없거나 모양이 틀렸다. 메시지에 값(일부도)을 넣지 않는다."""


@dataclass(frozen=True)
class SlackSettings:
    app_token: str
    bot_token: str
    channel: str
    member_id: str

    def __repr__(self) -> str:  # 토큰이 로그·예외로 새지 않게
        return "SlackSettings(<hidden>)"


def read_settings(environ: Mapping[str, str] = os.environ) -> SlackSettings:
    values = {}
    for name, shape in _SHAPES.items():
        value = environ.get(name, "").strip()
        if not value:
            raise SlackSetupError(f"{name} is not set (put it in the environment; there is no default)")
        if not shape.fullmatch(value):
            raise SlackSetupError(f"{name} does not have the expected shape")
        values[name] = value
    return SlackSettings(values[APP_TOKEN_VAR], values[BOT_TOKEN_VAR], values[CHANNEL_VAR], values[MEMBER_VAR])


@dataclass(frozen=True)
class Click:
    """버튼 클릭 하나에서 쓰는 값. 모양이 틀리면 parse_click 이 None 을 돌려준다."""

    value: str
    who: Approver


def parse_click(payload: Any) -> Click | None:
    """Socket Mode 'interactive' 봉투의 block_actions 페이로드 → Click. 다른 것은 None."""
    if not isinstance(payload, dict) or payload.get("type") != "block_actions":
        return None
    try:
        user = payload["user"]["id"]
        channel = payload["channel"]["id"]
        bot_id = payload["message"]["bot_id"]
        message_ts = payload["container"]["message_ts"]
        actions = payload["actions"]
    except (KeyError, TypeError):
        return None
    if not (isinstance(actions, list) and len(actions) == 1 and isinstance(actions[0], dict)):
        return None
    value = actions[0].get("value")
    fields = (user, channel, bot_id, message_ts, value)
    if not all(isinstance(field, str) and field for field in fields):
        return None
    if not (_ID.fullmatch(user) and _ID.fullmatch(channel) and _ID.fullmatch(bot_id)) or len(value) > 64:
        return None
    return Click(value, Approver("slack", user, channel=channel, bot_id=bot_id, message_ts=message_ts))


def buttons(approve_value: str, reject_value: str) -> dict[str, Any]:
    return {
        "type": "actions",
        "elements": [
            {"type": "button", "action_id": "approve", "style": "primary",
             "text": {"type": "plain_text", "text": "승인"}, "value": approve_value},
            {"type": "button", "action_id": "reject", "style": "danger",
             "text": {"type": "plain_text", "text": "거부"}, "value": reject_value},
        ],
    }


def section(text: str) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


# ---- 연결 확인(slack-check) ----
class Web(Protocol):
    def chat_postMessage(self, **kwargs: Any) -> Mapping[str, Any]: ...  # noqa: N802
    def chat_update(self, **kwargs: Any) -> Mapping[str, Any]: ...


class Socket(Protocol):
    socket_mode_request_listeners: list[Callable[..., None]]

    def connect(self) -> None: ...
    def close(self) -> None: ...
    def send_socket_mode_response(self, response: Any) -> None: ...


@dataclass(frozen=True)
class CheckResult:
    posted: bool
    clicked: bool
    fields_present: bool = False
    member_matches: bool = False
    channel_matches: bool = False
    message_matches: bool = False
    value_matches: bool = False
    updated: bool = False
    connected: bool = False  # 진단: 게시 직후 Socket Mode 연결이 살아 있었나
    envelopes: str = ""  # 진단: 기다리는 동안 받은 봉투 종류와 수(예: hello:1,interactive:1)

    @property
    def ok(self) -> bool:
        return all((self.posted, self.clicked, self.fields_present, self.member_matches, self.channel_matches,
                    self.message_matches, self.value_matches, self.updated))


def _ack(client: Socket, envelope_id: str) -> None:
    from slack_sdk.socket_mode.response import SocketModeResponse

    client.send_socket_mode_response(SocketModeResponse(envelope_id=envelope_id))


def run_check(
    settings: SlackSettings,
    web: Web,
    socket: Socket,
    *,
    wait_seconds: float,
    ack: Callable[[Socket, str], None] = _ack,
) -> CheckResult:
    """합성 메시지를 올리고 클릭 1회를 기다린다. 결과는 참·거짓만(ID·토큰은 돌려주지 않는다)."""
    clicks: queue.Queue[Any] = queue.Queue()
    seen: dict[str, int] = {}

    def listener(client: Socket, request: Any) -> None:
        # 3초 안에 ack 하라는 Slack 규칙: 받자마자 ack 하고, 판단은 큐 뒤에서 한다
        seen[str(request.type)] = seen.get(str(request.type), 0) + 1
        if getattr(request, "envelope_id", None):
            ack(client, request.envelope_id)
        if request.type == "interactive":
            clicks.put(request.payload)

    def diag() -> dict[str, Any]:
        is_connected = getattr(socket, "is_connected", None)
        return {"connected": bool(is_connected()) if callable(is_connected) else False,
                "envelopes": ",".join(f"{k}:{v}" for k, v in sorted(seen.items()))}

    socket.socket_mode_request_listeners.append(listener)
    socket.connect()
    try:
        posted = web.chat_postMessage(
            channel=settings.channel,
            text=CHECK_TEXT,
            blocks=[section(f"*{CHECK_TEXT}*\n클러스터를 바꾸지 않는 연결 시험이다. 아무 버튼이나 한 번 누른다."),
                    buttons("check:approve", "check:reject")],
        )
        ts = str(posted.get("ts", ""))
        if not posted.get("ok") or not ts:
            return CheckResult(posted=False, clicked=False)
        try:
            payload = clicks.get(timeout=wait_seconds)
        except queue.Empty:
            updated = web.chat_update(channel=settings.channel, ts=ts, text=CHECK_TEXT,
                                      blocks=[section(f"*{CHECK_TEXT}*: 시간 안에 클릭이 오지 않았다")])
            return CheckResult(posted=True, clicked=False, updated=bool(updated.get("ok")), **diag())
        click = parse_click(payload)
        result = CheckResult(
            posted=True,
            clicked=True,
            fields_present=click is not None,
            member_matches=click is not None and click.who.user == settings.member_id,
            channel_matches=click is not None and click.who.channel == settings.channel,
            message_matches=click is not None and click.who.message_ts == ts,
            value_matches=click is not None and click.value in CHECK_VALUES,
        )
        verdict = "확인됨" if all((result.fields_present, result.member_matches, result.channel_matches,
                                   result.message_matches, result.value_matches)) else "값이 기대와 다름"
        updated = web.chat_update(channel=settings.channel, ts=ts, text=CHECK_TEXT,
                                  blocks=[section(f"*{CHECK_TEXT}*: 클릭 받음, {verdict}")])
        return CheckResult(**{**result.__dict__, "updated": bool(updated.get("ok")), **diag()})
    finally:
        socket.close()


def slack_check(wait_seconds: float = 120.0, environ: Mapping[str, str] = os.environ) -> CheckResult:
    """실제 Slack 에 붙는 연결 확인. 토큰은 slack_sdk 객체 안에만 둔다."""
    from slack_sdk import WebClient
    from slack_sdk.socket_mode import SocketModeClient

    settings = read_settings(environ)
    web = WebClient(token=settings.bot_token)
    socket = SocketModeClient(app_token=settings.app_token, web_client=web)
    return run_check(settings, web, socket, wait_seconds=wait_seconds)


# ---- 실행기용: 승인 메시지 게시·고치기(Notifier), 클릭 받기(Receiver), 클릭 → 실행기 ----
MAX_SECTION = 2900  # Slack section 글자 상한 3000 의 여유
STOP_NOTE = "긴급 중단은 모든 대기 요청을 취소한다. 재개는 PC 에서 'resume --confirm' 만 된다."
_VALUE = re.compile(r"(approve|reject|stop):([0-9a-f]{8})")


def _escape(text: str) -> str:
    # 모델·알람·사람이 쓴 글: U4 와 같은 방식으로 가리고 이스케이프(링크·단체 호출 못 넣게)
    from ops_agent.responder.slack import escape

    return escape(text)


def _yes_no(value: bool | None, yes: str, no: str) -> str:
    return "모름" if value is None else (yes if value else no)


def facts_line(request: Any, facts: Any) -> str:
    """승인 메시지의 '지금 값' 줄. 모델이 아니라 실행기가 읽은 값이다(U5 계획 16절)."""
    parts = []
    if request.target == "collector":
        parts.append(f"세션 {_yes_no(facts.session_open, '열림', '닫힘')}")
        parts.append(f"종가 단일가 {_yes_no(facts.closing_auction, '중', '아님')}")
        age = facts.last_trade_age_seconds
        parts.append(f"마지막 체결 {'모름' if age is None else f'{age:.0f}초 전'}")
        gap = facts.not_subscribed_seconds
        parts.append(f"구독 끊김 {'모름' if gap is None else f'{gap:.0f}초'}")
        parts.append(f"레플리카 {'모름' if facts.collector_replicas is None else facts.collector_replicas}")
    else:
        parts.append(f"risk rollout {_yes_no(facts.risk_ready, '정상', '진행 중')}")
    return " · ".join(parts)


def request_blocks(request: Any, facts: Any, note: str) -> list[dict[str, Any]]:
    from ops_agent.common import KST
    from ops_agent.actions.model import parse_utc

    label = request.title
    drill = " [시험: 서버 dry-run, 클러스터 안 바뀜]" if request.drill else ""
    who = "AI 제안" if request.origin.startswith("ai:") else "사람(PC)"
    expires = parse_utc(request.expires_at).astimezone(KST).strftime("%H:%M")
    lines = [
        f"*[조치 요청] {label}*{drill}",
        f"요청 `{request.id}` · {who} · 만료 {expires} KST(10분)",
    ]
    if request.alerts:
        lines.append(f"알람: {_escape(', '.join(request.alerts))}")
    if request.why:
        lines.append(f"근거: {_escape(request.why)}")
    lines.append(f"지금 값(실행기가 읽음): {facts_line(request, facts)}")
    if note:
        lines.append(note)
    lines.append("_승인 전에 런북의 확인 명령을 먼저 본다. 실행 직전에 같은 조건을 다시 확인하고, 걸리면 실행하지 않는다._")
    text = "\n".join(lines)[:MAX_SECTION]
    approve: dict[str, Any] = {
        "type": "button", "action_id": "approve", "style": "primary",
        "text": {"type": "plain_text", "text": "승인"}, "value": f"approve:{request.id}",
    }
    if request.target == "collector" and not request.drill:
        approve["confirm"] = {
            "title": {"type": "plain_text", "text": "collector 조치"},
            "text": {"type": "plain_text", "text": f"{label}. " + (
                "연습 구역에서만 실행된다. 진행할까?" if request.env == "replay" else "수집이 잠시 멈춘다. 진행할까?")},
            "confirm": {"type": "plain_text", "text": "승인"},
            "deny": {"type": "plain_text", "text": "취소"},
        }
    stop = {
        "type": "button", "action_id": "stop", "text": {"type": "plain_text", "text": "긴급 중단"},
        "value": f"stop:{request.id}",
        "confirm": {
            "title": {"type": "plain_text", "text": "긴급 중단"},
            "text": {"type": "plain_text", "text": STOP_NOTE},
            "confirm": {"type": "plain_text", "text": "중단"},
            "deny": {"type": "plain_text", "text": "취소"},
        },
    }
    reject = {"type": "button", "action_id": "reject", "style": "danger",
              "text": {"type": "plain_text", "text": "거부"}, "value": f"reject:{request.id}"}
    return [section(text), {"type": "actions", "elements": [approve, reject, stop]}]


def _error_code(error: Exception) -> str:
    response = getattr(error, "response", None)
    code = response.get("error") if hasattr(response, "get") else None
    return str(code or type(error).__name__)


class SlackNotifier:
    """실행기 → Slack. 실패해도 실행기를 멈추지 않는다(오류 코드만 기록). 요청은 CLI 로도 승인할 수 있다."""

    def __init__(self, web: Web, channel: str) -> None:
        self.web, self.channel = web, channel

    def post_request(self, request: Any, facts: Any, guard_note: str) -> dict[str, str] | None:
        try:
            blocks = request_blocks(request, facts, guard_note)
            response = self.web.chat_postMessage(channel=self.channel, text=f"[조치 요청] {request.title}",
                                                 blocks=blocks)
        except Exception as error:  # noqa: BLE001 - Slack 실패는 기록만
            log.error("slack post failed: %s", _error_code(error))
            return None
        ts = str(response.get("ts", ""))
        return {"channel": self.channel, "ts": ts} if response.get("ok") and ts else None

    def update_request(self, request: Any, message: dict[str, str] | None, text: str) -> None:
        line = f"*[조치 요청] {request.title}* `{request.id}`\n{text}"[:MAX_SECTION]
        try:
            if message and message.get("ts"):
                self.web.chat_update(channel=message["channel"], ts=message["ts"], text=line, blocks=[section(line)])
            else:
                self.web.chat_postMessage(channel=self.channel, text=line, blocks=[section(line)])
        except Exception as error:  # noqa: BLE001
            log.error("slack update failed: %s", _error_code(error))

    def notice(self, text: str) -> None:
        try:
            self.web.chat_postMessage(channel=self.channel, text=text[:MAX_SECTION])
        except Exception as error:  # noqa: BLE001
            log.error("slack notice failed: %s", _error_code(error))


class SlackReceiver:
    """Socket Mode 로 클릭을 받아 큐에 넣는다. 판단은 실행기 스레드가 한다(받자마자 ack 만)."""

    def __init__(self, socket: Socket, ack: Callable[[Socket, str], None] = _ack) -> None:
        self.socket = socket
        self.clicks: queue.Queue[Any] = queue.Queue()
        self._ack = ack

        def listener(client: Socket, request: Any) -> None:
            if getattr(request, "envelope_id", None):
                self._ack(client, request.envelope_id)
            if request.type == "interactive":
                self.clicks.put(request.payload)

        socket.socket_mode_request_listeners.append(listener)

    def start(self) -> None:
        self.socket.connect()

    def use_app_token(self, token: str) -> None:
        """갱신한 앱 토큰을 다음 재연결부터 쓴다. 지금 연결은 끊지 않는다(살아 있는 토큰은 두 개까지)."""
        self.socket.app_token = token

    def close(self) -> None:
        self.socket.close()

    def drain(self) -> list[Any]:
        items = []
        while True:
            try:
                items.append(self.clicks.get_nowait())
            except queue.Empty:
                return items


def dispatch_click(daemon: Any, payload: Any) -> str:
    """클릭 하나를 실행기에 넘긴다. 돌려주는 값은 기록용 한 단어."""
    click = parse_click(payload)
    if click is None:
        return "ignored"
    match = _VALUE.fullmatch(click.value)
    if match is None:
        return "ignored"
    kind, request_id = match.groups()
    if kind == "approve":
        return daemon.approve(request_id, click.who).status
    if kind == "reject":
        return daemon.reject(request_id, click.who).status
    daemon.stop(click.who, f"slack stop button on {request_id}")
    return "stopped"


@dataclass
class SlackRuntime:
    notifier: SlackNotifier
    receiver: SlackReceiver
    bot_id: str
    settings: SlackSettings
    keeper: Any = None  # slack_token.TokenKeeper(회전 토큰일 때만)


def connect_runtime(settings: SlackSettings) -> SlackRuntime:
    """실제 Slack. 봇 ID 는 auth.test 로 받는다(승인 확인에 씀)."""
    from slack_sdk import WebClient
    from slack_sdk.socket_mode import SocketModeClient

    web = WebClient(token=settings.bot_token)
    bot_id = str(web.auth_test().get("bot_id") or "")
    if not _ID.fullmatch(bot_id):
        raise SlackSetupError("auth.test did not return a bot id")
    receiver = SlackReceiver(SocketModeClient(app_token=settings.app_token, web_client=web))
    return SlackRuntime(SlackNotifier(web, settings.channel), receiver, bot_id, settings)
