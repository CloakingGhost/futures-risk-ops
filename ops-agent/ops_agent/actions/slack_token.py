"""Slack 앱 수준 토큰 자동 갱신(토큰 회전). U5, 2026-12-15 사용자 결정.

앱 토큰 회전이 켜진 Slack 앱의 앱 수준 토큰(`xoxe.xapp-`)은 발급 12시간 뒤 만료된다. 만료되면 Socket Mode 가
다시 붙지 못해 승인 버튼이 멈춘다(2026-12-14 S7 에서 `token_expired` 로 확인). 그래서 실행기가 만료 전에
refresh 토큰으로 새 토큰을 받는다.

환경변수(값은 .env 에 두고 래퍼 run-actions.ps1 이 넘긴다. 셋 다 있거나 셋 다 없어야 한다):
  SLACK_APP_REFRESH_TOKEN  앱 토큰의 refresh 토큰(`xoxe-1-`). 한 번 쓰면 버려진다
  SLACK_CLIENT_ID          앱의 Client ID
  SLACK_CLIENT_SECRET      앱의 Client Secret
셋 다 없으면 갱신하지 않는다(회전 없는 `xapp-` 토큰은 만료되지 않는다).

상태 파일 <데이터 폴더>/slack-app-token.json (저장소 밖, %LOCALAPPDATA%):
  refresh 토큰은 일회용이라 받은 새 값을 어딘가에 남겨야 다음 갱신을 할 수 있다. 실행기는 .env 를 고치지 않고
  이 파일에만 쓴다(임시 파일에 쓰고 한 번에 바꿔 끼운다). 파일이 있으면 환경변수의 앱 토큰보다 이 파일이 먼저다.
  단, 사용자가 Slack 에서 토큰을 새로 받아 .env 의 refresh 토큰을 바꿨으면(파일이 만들어진 바탕과 다르면)
  파일을 버리고 .env 에서 다시 시작한다. 값은 출력·로그·예외 어디에도 쓰지 않는다.

가정(Slack 문서 docs.slack.dev 'Using token rotation' 기준, 2026-12-15 확인):
  - 갱신은 oauth.v2.access(grant_type=refresh_token, client_id, client_secret, refresh_token)이고, 응답에 새
    access_token·refresh_token·expires_in 이 온다. 살아 있는 토큰은 두 개까지라 갱신해도 지금 연결은 끊기지 않는다.
  - refresh 토큰 자체는 만료되지 않는다(쓰면 버려질 뿐). 확인하지 못했다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger("ops_agent.actions")

REFRESH_VAR = "SLACK_APP_REFRESH_TOKEN"
CLIENT_ID_VAR = "SLACK_CLIENT_ID"
CLIENT_SECRET_VAR = "SLACK_CLIENT_SECRET"
_SHAPES = {
    REFRESH_VAR: re.compile(r"xoxe-1-[A-Za-z0-9-]+"),
    CLIENT_ID_VAR: re.compile(r"[0-9]+\.[0-9]+"),
    CLIENT_SECRET_VAR: re.compile(r"[A-Za-z0-9]{16,64}"),
}
_APP_TOKEN = re.compile(r"(xoxe\.)?xapp-[A-Za-z0-9-]+")
STATE_FILE = "slack-app-token.json"
# 만료 2시간 전에 갱신한다(12시간 토큰이면 약 10시간마다). PC 가 그보다 오래 잠들면 깨어나자마자 갱신한다
MARGIN = timedelta(hours=2)
DEFAULT_LIFETIME_SECONDS = 12 * 3600
# 실패하면 이만큼 기다렸다가 다시 한다(Slack 에 몰아서 부르지 않게)
RETRY_AFTER = timedelta(minutes=10)


class TokenRotationError(RuntimeError):
    """설정이 틀렸거나 갱신이 실패했다. 메시지에는 이름과 오류 코드만 넣는다(값은 일부도 넣지 않는다)."""


@dataclass(frozen=True)
class RotationSettings:
    refresh_token: str
    client_id: str
    client_secret: str

    def __repr__(self) -> str:  # 값이 로그·예외로 새지 않게
        return "RotationSettings(<hidden>)"


def read_rotation(environ: Mapping[str, str] = os.environ) -> RotationSettings | None:
    values = {name: environ.get(name, "").strip() for name in _SHAPES}
    present = [name for name, value in values.items() if value]
    if not present:
        return None
    if len(present) != len(_SHAPES):
        missing = ", ".join(name for name in _SHAPES if name not in present)
        raise TokenRotationError(f"token rotation needs all three values; missing: {missing}")
    for name, shape in _SHAPES.items():
        if not shape.fullmatch(values[name]):
            raise TokenRotationError(f"{name} does not have the expected shape")
    return RotationSettings(values[REFRESH_VAR], values[CLIENT_ID_VAR], values[CLIENT_SECRET_VAR])


def _seed(refresh_token: str) -> str:
    """상태 파일이 어느 .env refresh 토큰에서 시작했는지 알아보는 표시(해시 앞 16자, 값이 아니다)."""
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()[:16]


Refresher = Callable[[str, str, str], Mapping[str, Any]]


def slack_refresh(client_id: str, client_secret: str, refresh_token: str) -> Mapping[str, Any]:
    """실제 Slack 호출. 오류는 Slack 오류 코드만 담아 올린다."""
    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError

    try:
        response = WebClient().oauth_v2_access(client_id=client_id, client_secret=client_secret,
                                               grant_type="refresh_token", refresh_token=refresh_token)
    except SlackApiError as error:
        code = error.response.get("error") if hasattr(error.response, "get") else None
        raise TokenRotationError(f"slack refused the refresh ({code or 'unknown'})") from None
    except Exception as error:  # noqa: BLE001 - 네트워크 오류 등은 종류만
        raise TokenRotationError(f"refresh call failed ({type(error).__name__})") from None
    return dict(response.data) if hasattr(response, "data") else dict(response)


class TokenKeeper:
    """앱 토큰을 들고 있다가 만료 전에 갱신한다. 실행기 스레드 하나만 부른다(동시에 두 번 갱신하지 않는다)."""

    def __init__(self, rotation: RotationSettings, env_app_token: str, data_dir: Path,
                 refresher: Refresher = slack_refresh) -> None:
        self.rotation = rotation
        self.env_app_token = env_app_token
        self.path = Path(data_dir) / STATE_FILE
        self.refresher = refresher
        self.state = self._load()
        self.next_try: datetime | None = None

    def __repr__(self) -> str:
        return "TokenKeeper(<hidden>)"

    def _load(self) -> dict[str, str] | None:
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            ok = (isinstance(data, dict)
                  and isinstance(data.get("access_token"), str) and _APP_TOKEN.fullmatch(data["access_token"])
                  and isinstance(data.get("refresh_token"), str)
                  and _SHAPES[REFRESH_VAR].fullmatch(data["refresh_token"])
                  and isinstance(data.get("expires_at"), str) and datetime.fromisoformat(data["expires_at"]).tzinfo
                  and isinstance(data.get("seed"), str))
        except (OSError, ValueError):
            ok = False
        if not ok:
            log.warning("slack token state is unreadable; starting again from the environment")
            return None
        if data["seed"] != _seed(self.rotation.refresh_token):
            # 사용자가 .env 의 refresh 토큰을 바꿨다(Slack 에서 새로 받음). 그쪽이 새 값이다
            log.info("slack refresh token in the environment changed; ignoring the saved token state")
            return None
        return data

    @property
    def app_token(self) -> str:
        return self.state["access_token"] if self.state else self.env_app_token

    def expires_at(self) -> datetime | None:
        return datetime.fromisoformat(self.state["expires_at"]) if self.state else None

    def due(self, now: datetime) -> bool:
        if self.next_try is not None and now < self.next_try:
            return False
        expires = self.expires_at()
        # 상태 파일이 없으면 .env 토큰의 만료 시각을 모른다: 바로 갱신해서 알아낸다
        return expires is None or now >= expires - MARGIN

    def refresh(self, now: datetime) -> str:
        """새 토큰을 받아 상태 파일에 쓰고 돌려준다. 실패하면 TokenRotationError(상태는 그대로)."""
        refresh_token = self.state["refresh_token"] if self.state else self.rotation.refresh_token
        self.next_try = now + RETRY_AFTER  # 실패해도 바로 다시 부르지 않게
        response = self.refresher(self.rotation.client_id, self.rotation.client_secret, refresh_token)
        if not response.get("ok", False):
            raise TokenRotationError(f"slack refused the refresh ({response.get('error') or 'unknown'})")
        access, new_refresh, expires_in = (response.get("access_token"), response.get("refresh_token"),
                                           response.get("expires_in"))
        if not (isinstance(access, str) and _APP_TOKEN.fullmatch(access)
                and isinstance(new_refresh, str) and _SHAPES[REFRESH_VAR].fullmatch(new_refresh)):
            raise TokenRotationError("refresh response does not have the expected shape")
        if not (isinstance(expires_in, int) and not isinstance(expires_in, bool) and 600 <= expires_in <= 7 * 86400):
            # 옛 refresh 토큰은 이미 버려졌다. 새 값을 잃지 않도록 저장은 하고, 만료는 문서의 12시간으로 본다
            log.warning("refresh response has no usable expires_in; assuming 12 hours")
            expires_in = DEFAULT_LIFETIME_SECONDS
        state = {
            "access_token": access,
            "refresh_token": new_refresh,
            "expires_at": (now + timedelta(seconds=expires_in)).astimezone(timezone.utc).isoformat(),
            "refreshed_at": now.astimezone(timezone.utc).isoformat(),
            "seed": _seed(self.rotation.refresh_token),
        }
        self._save(state)
        self.state = state
        self.next_try = None
        log.info("slack app token rotated; next rotation after %s",
                 (datetime.fromisoformat(state["expires_at"]) - MARGIN).isoformat(timespec="minutes"))
        return access

    def _save(self, state: dict[str, str]) -> None:
        # 쓰다 끊겨도 반쪽 파일이 남지 않게 임시 파일에 쓰고 한 번에 바꿔 끼운다.
        # 여기서 실패하면 새 refresh 토큰을 잃는다: Slack 앱 설정에서 토큰을 새로 받아 .env 에 넣어야 한다
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(state), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as error:
            raise TokenRotationError(
                f"could not save the rotated token ({type(error).__name__}); issue new tokens in the Slack app "
                "settings and put them in .env") from None
