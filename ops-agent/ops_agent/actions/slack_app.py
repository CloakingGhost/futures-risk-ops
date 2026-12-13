"""Slack 승인 경로(U5 PR-B). 받기는 Socket Mode(PC 가 밖으로 여는 웹소켓, 들어오는 포트 없음), 보내기는 Web API.

환경변수(값은 .env 에 두고 래퍼가 이 네 줄만 넘긴다. 출력·기록하지 않는다):
  SLACK_APP_TOKEN          앱 수준 토큰(connections:write). Socket Mode 연결용
  SLACK_BOT_TOKEN          봇 토큰(chat:write). 승인 메시지 게시·고치기용
  SLACK_APPROVALS_CHANNEL  승인 채널 ID. 이 채널에서 온 클릭만 인정
  SLACK_MEMBER_ID          승인자 멤버 ID. 이 사람의 클릭만 인정

slack-check 는 연결 확인용이다(U5 S1(b)): 합성 메시지 1건에 버튼 2개를 달아 올리고, 클릭 1회를 받아
필요한 값(user·channel·api_app_id·message ts·버튼 값)이 오는지 보고, 메시지를 결과 줄로 고친다. 클러스터는 건드리지 않는다.
"""

from __future__ import annotations

import os
import queue
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from ops_agent.actions.service import Approver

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
        app_id = payload["api_app_id"]
        message_ts = payload["container"]["message_ts"]
        actions = payload["actions"]
    except (KeyError, TypeError):
        return None
    if not (isinstance(actions, list) and len(actions) == 1 and isinstance(actions[0], dict)):
        return None
    value = actions[0].get("value")
    fields = (user, channel, app_id, message_ts, value)
    if not all(isinstance(field, str) and field for field in fields):
        return None
    if not (_ID.fullmatch(user) and _ID.fullmatch(channel) and _ID.fullmatch(app_id)) or len(value) > 64:
        return None
    return Click(value, Approver("slack", user, channel=channel, app_id=app_id, message_ts=message_ts))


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
