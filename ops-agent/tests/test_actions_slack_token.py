"""Slack 앱 토큰 자동 갱신(slack_token, cli 연결부). 토큰·비밀은 모두 FAKE 가 든 합성값이다(네트워크 없음)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from ops_agent.actions import cli, slack_token
from ops_agent.actions.slack_token import MARGIN, RETRY_AFTER, STATE_FILE, TokenKeeper, TokenRotationError

T0 = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)
ENV_APP = "xoxe.xapp-1-AFAKE00001-0000-FAKEENVAPP01"
ENV = {
    "SLACK_APP_REFRESH_TOKEN": "xoxe-1-FAKEREFRESH00",
    "SLACK_CLIENT_ID": "1111111111.2222222222",
    "SLACK_CLIENT_SECRET": "FAKESECRET0000000000000000000001",
}
SECRETS = [ENV_APP, *ENV.values()]


class FakeSlack:
    """oauth.v2.access 흉내. 호출마다 새 토큰 쌍을 주고, 받은 refresh 토큰을 적어 둔다."""

    def __init__(self, *, fail: str | None = None, expires_in: Any = 43200, raise_error: bool = False) -> None:
        self.calls: list[str] = []
        self.fail, self.expires_in, self.raise_error = fail, expires_in, raise_error

    def __call__(self, client_id: str, client_secret: str, refresh_token: str) -> dict[str, Any]:
        assert (client_id, client_secret) == (ENV["SLACK_CLIENT_ID"], ENV["SLACK_CLIENT_SECRET"])
        self.calls.append(refresh_token)
        if self.raise_error:
            raise TokenRotationError("refresh call failed (URLError)")
        if self.fail:
            return {"ok": False, "error": self.fail}
        n = len(self.calls)
        return {"ok": True, "token_type": "app", "access_token": f"xoxe.xapp-1-AFAKE00001-{n:04d}-FAKENEWAPP",
                "refresh_token": f"xoxe-1-FAKEREFRESH{n:02d}", "expires_in": self.expires_in}


def keeper(tmp_path, slack: FakeSlack, env: dict[str, str] | None = None) -> TokenKeeper:
    rotation = slack_token.read_rotation(env or ENV)
    assert rotation is not None
    return TokenKeeper(rotation, ENV_APP, tmp_path, refresher=slack)


def state(tmp_path) -> dict[str, str]:
    return json.loads((tmp_path / STATE_FILE).read_text(encoding="utf-8"))


# ---- 설정 읽기 ----
def test_no_rotation_values_means_no_rotation():
    assert slack_token.read_rotation({}) is None


@pytest.mark.parametrize("missing", list(ENV))
def test_rotation_needs_all_three_values_and_names_only_the_missing_one(missing):
    env = {k: v for k, v in ENV.items() if k != missing}
    with pytest.raises(TokenRotationError) as raised:
        slack_token.read_rotation(env)
    assert missing in str(raised.value)
    assert not any(value in str(raised.value) for value in SECRETS)


@pytest.mark.parametrize("name,bad", [("SLACK_APP_REFRESH_TOKEN", "xoxb-FAKE"), ("SLACK_CLIENT_ID", "FAKEID"),
                                      ("SLACK_CLIENT_SECRET", "FAKE-SHORT")])
def test_bad_shapes_are_refused_without_the_value(name, bad):
    with pytest.raises(TokenRotationError) as raised:
        slack_token.read_rotation({**ENV, name: bad})
    assert name in str(raised.value) and bad not in str(raised.value)


def test_values_do_not_show_in_repr(tmp_path):
    k = keeper(tmp_path, FakeSlack())
    assert not any(value in repr(k) + repr(k.rotation) for value in SECRETS)


# ---- 갱신 ----
def test_first_start_refreshes_with_the_env_refresh_token_and_saves_the_new_pair(tmp_path):
    slack = FakeSlack()
    k = keeper(tmp_path, slack)
    assert k.app_token == ENV_APP and k.due(T0)  # 상태 파일이 없으면 .env 토큰의 만료를 모른다
    token = k.refresh(T0)
    assert slack.calls == [ENV["SLACK_APP_REFRESH_TOKEN"]]
    saved = state(tmp_path)
    assert saved["access_token"] == token == k.app_token
    assert saved["refresh_token"] == "xoxe-1-FAKEREFRESH01"
    assert datetime.fromisoformat(saved["expires_at"]) == T0 + timedelta(hours=12)
    assert not (tmp_path / (STATE_FILE + ".tmp")).exists()


def test_restart_uses_the_saved_token_and_the_next_refresh_uses_the_saved_refresh_token(tmp_path):
    slack = FakeSlack()
    keeper(tmp_path, slack).refresh(T0)
    again = keeper(tmp_path, slack)  # 실행기 재시작
    assert again.app_token == state(tmp_path)["access_token"]
    assert not again.due(T0 + timedelta(hours=9, minutes=59))
    assert again.due(T0 + timedelta(hours=12) - MARGIN)
    again.refresh(T0 + timedelta(hours=10))
    # 일회용: 두 번째 갱신은 .env 의 값이 아니라 첫 갱신에서 받은 refresh 토큰을 쓴다
    assert slack.calls == [ENV["SLACK_APP_REFRESH_TOKEN"], "xoxe-1-FAKEREFRESH01"]
    assert state(tmp_path)["refresh_token"] == "xoxe-1-FAKEREFRESH02"


def test_new_tokens_in_env_replace_the_saved_state(tmp_path):
    slack = FakeSlack()
    keeper(tmp_path, slack).refresh(T0)
    # 사용자가 Slack 에서 토큰을 새로 받아 .env 를 바꿨다
    k = keeper(tmp_path, slack, {**ENV, "SLACK_APP_REFRESH_TOKEN": "xoxe-1-FAKEREISSUED"})
    assert k.app_token == ENV_APP and k.due(T0)
    k.refresh(T0)
    assert slack.calls[-1] == "xoxe-1-FAKEREISSUED"


def test_unreadable_state_falls_back_to_the_environment(tmp_path, caplog):
    (tmp_path / STATE_FILE).write_text("{not json", encoding="utf-8")
    k = keeper(tmp_path, FakeSlack())
    assert k.app_token == ENV_APP and k.due(T0)
    assert "unreadable" in caplog.text


@pytest.mark.parametrize("slack", [FakeSlack(fail="invalid_refresh_token"), FakeSlack(raise_error=True)],
                         ids=["slack-refused", "network"])
def test_failed_refresh_keeps_the_state_and_waits_before_retrying(tmp_path, slack):
    k = keeper(tmp_path, slack)
    with pytest.raises(TokenRotationError) as raised:
        k.refresh(T0)
    assert not any(value in str(raised.value) for value in SECRETS)
    assert not (tmp_path / STATE_FILE).exists() and k.app_token == ENV_APP
    assert not k.due(T0 + RETRY_AFTER - timedelta(seconds=1))
    assert k.due(T0 + RETRY_AFTER)


def test_response_without_tokens_is_refused(tmp_path):
    k = TokenKeeper(slack_token.read_rotation(ENV), ENV_APP, tmp_path,
                    refresher=lambda *a: {"ok": True, "access_token": "xoxb-FAKE", "refresh_token": "x"})
    with pytest.raises(TokenRotationError):
        k.refresh(T0)
    assert not (tmp_path / STATE_FILE).exists()


def test_odd_lifetime_still_saves_the_new_refresh_token(tmp_path, caplog):
    # 옛 refresh 토큰은 이미 버려졌으니 새 값을 잃으면 안 된다
    k = keeper(tmp_path, FakeSlack(expires_in="soon"))
    k.refresh(T0)
    assert state(tmp_path)["refresh_token"] == "xoxe-1-FAKEREFRESH01"
    assert datetime.fromisoformat(state(tmp_path)["expires_at"]) == T0 + timedelta(hours=12)
    assert "assuming 12 hours" in caplog.text


def test_log_lines_carry_no_values_and_stay_english(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="ops_agent.actions")
    k = keeper(tmp_path, FakeSlack())
    k.refresh(T0)
    assert "rotated" in caplog.text and caplog.text.isascii()
    assert not any(value in caplog.text for value in [*SECRETS, state(tmp_path)["access_token"],
                                                       state(tmp_path)["refresh_token"]])


# ---- 실행기 루프 연결 ----
class Receiver:
    def __init__(self) -> None:
        self.tokens: list[str] = []

    def use_app_token(self, token: str) -> None:
        self.tokens.append(token)


def test_cli_rotates_at_start_and_hands_the_new_token_to_the_socket_when_due(tmp_path, monkeypatch):
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    slack = FakeSlack()
    k = cli.token_keeper(SimpleNamespace(app_token=ENV_APP), tmp_path, T0, refresher=slack)
    assert len(slack.calls) == 1 and k.app_token != ENV_APP
    runtime = SimpleNamespace(keeper=k, receiver=Receiver())
    cli.rotate_if_due(runtime, T0 + timedelta(hours=1))
    assert runtime.receiver.tokens == []  # 아직 아니다
    cli.rotate_if_due(runtime, T0 + timedelta(hours=10))
    assert runtime.receiver.tokens == [k.app_token] and len(slack.calls) == 2


def test_cli_keeps_going_when_rotation_fails(tmp_path, monkeypatch, caplog):
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    k = cli.token_keeper(SimpleNamespace(app_token=ENV_APP), tmp_path, T0, refresher=FakeSlack(fail="invalid_auth"))
    assert k.app_token == ENV_APP  # 실패해도 가진 토큰으로 붙어 본다
    runtime = SimpleNamespace(keeper=k, receiver=Receiver())
    cli.rotate_if_due(runtime, T0 + RETRY_AFTER)
    assert runtime.receiver.tokens == [] and "retrying in 10 minutes" in caplog.text
    assert "invalid_auth" in caplog.text


def test_cli_without_rotation_values_has_no_keeper(tmp_path, monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    assert cli.token_keeper(SimpleNamespace(app_token=ENV_APP), tmp_path, T0) is None
    cli.rotate_if_due(SimpleNamespace(keeper=None, receiver=Receiver()), T0)  # 아무 일도 없다
    cli.rotate_if_due(None, T0)


def test_receiver_switches_the_socket_token_without_reconnecting():
    from ops_agent.actions.slack_app import SlackReceiver

    socket = SimpleNamespace(app_token=ENV_APP, socket_mode_request_listeners=[], connects=0)
    SlackReceiver(socket).use_app_token("xoxe.xapp-1-AFAKE00001-0002-FAKENEWAPP")
    assert socket.app_token.endswith("FAKENEWAPP") and socket.connects == 0
