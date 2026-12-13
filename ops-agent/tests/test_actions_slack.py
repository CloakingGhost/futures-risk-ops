"""Slack 승인 경로: 설정 읽기, 클릭 파싱, 연결 확인 흐름. 토큰·ID 는 모두 FAKE 가 든 합성값이다(네트워크 없음)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from ops_agent.actions import slack_app

ENV = {
    "SLACK_APP_TOKEN": "xapp-1-AFAKE00001-0000-FAKEVALUE01",
    "SLACK_BOT_TOKEN": "xoxb-0000-0000-FAKEVALUE02",
    "SLACK_APPROVALS_CHANNEL": "CFAKE00001",
    "SLACK_MEMBER_ID": "UFAKE00001",
}


def _payload(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "block_actions",
        "user": {"id": "UFAKE00001"},
        "channel": {"id": "CFAKE00001"},
        "api_app_id": "AFAKE00001",
        "container": {"message_ts": "1765500000.000001"},
        "actions": [{"action_id": "approve", "value": "check:approve"}],
    }
    payload.update(changes)
    return payload


def test_settings_are_read_from_the_environment_and_never_shown():
    settings = slack_app.read_settings(ENV)
    assert settings.channel == "CFAKE00001"
    assert "FAKEVALUE" not in repr(settings)


@pytest.mark.parametrize("name", sorted(ENV))
def test_missing_or_misshaped_settings_fail_without_the_value(name):
    with pytest.raises(slack_app.SlackSetupError, match=name):
        slack_app.read_settings({**ENV, name: ""})
    wrong = "FAKEWRONG-" + ENV[name]
    with pytest.raises(slack_app.SlackSetupError) as error:
        slack_app.read_settings({**ENV, name: wrong})
    assert "FAKE" not in str(error.value).replace(name, "")


def test_app_token_with_the_xoxe_prefix_is_accepted():
    settings = slack_app.read_settings({**ENV, "SLACK_APP_TOKEN": "xoxe." + ENV["SLACK_APP_TOKEN"]})
    assert settings.app_token.startswith("xoxe.xapp-")


def test_click_is_parsed_into_an_approver():
    click = slack_app.parse_click(_payload())
    assert click is not None and click.value == "check:approve"
    assert (click.who.kind, click.who.user, click.who.channel, click.who.app_id, click.who.message_ts) == (
        "slack", "UFAKE00001", "CFAKE00001", "AFAKE00001", "1765500000.000001")


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "text",
        _payload(type="view_submission"),
        _payload(user={}),
        _payload(channel=None),
        _payload(actions=[]),
        _payload(actions=[{"value": "a"}, {"value": "b"}]),
        _payload(actions=[{"value": "x" * 65}]),
        _payload(user={"id": "u<!channel>"}),
        {k: v for k, v in _payload().items() if k != "container"},
    ],
)
def test_malformed_clicks_are_ignored(payload):
    assert slack_app.parse_click(payload) is None


class FakeWeb:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.posts: list[dict[str, Any]] = []
        self.updates: list[dict[str, Any]] = []

    def chat_postMessage(self, **kwargs: Any) -> dict[str, Any]:  # noqa: N802
        self.posts.append(kwargs)
        return {"ok": self.ok, "ts": "1765500000.000001" if self.ok else ""}

    def chat_update(self, **kwargs: Any) -> dict[str, Any]:
        self.updates.append(kwargs)
        return {"ok": True}


class FakeSocket:
    """connect 뒤 첫 게시가 끝나면 정해 둔 봉투를 리스너에 넣는다."""

    def __init__(self, web: FakeWeb, envelope: Any | None) -> None:
        self.web, self.envelope = web, envelope
        self.socket_mode_request_listeners: list = []
        self.acks: list[str] = []
        self.closed = False

    def connect(self) -> None:
        original = self.web.chat_postMessage

        def post_then_click(**kwargs: Any) -> dict[str, Any]:
            result = original(**kwargs)
            if self.envelope is not None:
                for listener in self.socket_mode_request_listeners:
                    listener(self, self.envelope)
            return result

        self.web.chat_postMessage = post_then_click  # type: ignore[method-assign]

    def close(self) -> None:
        self.closed = True

    def send_socket_mode_response(self, response: Any) -> None:
        raise AssertionError("tests inject ack")


def _run(web: FakeWeb, envelope: Any | None, wait: float = 0.05) -> tuple[slack_app.CheckResult, FakeSocket]:
    socket = FakeSocket(web, envelope)
    acks: list[str] = []
    result = slack_app.run_check(slack_app.read_settings(ENV), web, socket, wait_seconds=wait,
                                 ack=lambda client, envelope_id: acks.append(envelope_id))
    socket.acks = acks
    return result, socket


def _envelope(payload: Any, kind: str = "interactive") -> SimpleNamespace:
    return SimpleNamespace(type=kind, envelope_id="FAKE-envelope-1", payload=payload)


def test_check_passes_when_the_approver_clicks_the_posted_message():
    web = FakeWeb()
    result, socket = _run(web, _envelope(_payload()))
    assert result.ok
    assert socket.acks == ["FAKE-envelope-1"] and socket.closed
    assert web.posts[0]["channel"] == "CFAKE00001"
    assert "확인됨" in web.updates[0]["blocks"][0]["text"]["text"]


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"user": {"id": "UFAKE99999"}}, "member_matches"),
        ({"channel": {"id": "CFAKE99999"}}, "channel_matches"),
        ({"container": {"message_ts": "1765500000.999999"}}, "message_matches"),
        ({"actions": [{"value": "approve:a1b2c3d4"}]}, "value_matches"),
    ],
)
def test_check_reports_which_value_did_not_match(changes, field):
    result, _ = _run(FakeWeb(), _envelope(_payload(**changes)))
    assert not result.ok and getattr(result, field) is False


def test_check_without_a_click_times_out_and_still_closes():
    web = FakeWeb()
    result, socket = _run(web, None)
    assert (result.posted, result.clicked, result.updated, result.ok) == (True, False, True, False)
    assert socket.closed and "오지 않았다" in web.updates[0]["blocks"][0]["text"]["text"]


def test_non_interactive_envelopes_are_acked_but_ignored():
    result, socket = _run(FakeWeb(), _envelope({}, kind="hello"))
    assert socket.acks == ["FAKE-envelope-1"] and not result.clicked


def test_failed_post_stops_the_check():
    result, socket = _run(FakeWeb(ok=False), None)
    assert not result.posted and socket.closed


def test_cli_prints_only_yes_no(monkeypatch, capsys):
    from ops_agent.actions import cli

    fake = slack_app.CheckResult(posted=True, clicked=True, fields_present=True, member_matches=True,
                                 channel_matches=True, message_matches=True, value_matches=True, updated=True)
    monkeypatch.setattr(slack_app, "slack_check", lambda wait: fake)
    assert cli.main(["slack-check", "--wait", "1"]) == 0
    out = capsys.readouterr().out
    assert "OK: slack approval path works" in out and "FAKE" not in out


def test_cli_reports_missing_settings_without_values(monkeypatch, capsys):
    from ops_agent.actions import cli

    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    assert cli.main(["slack-check"]) == 1
    assert "SLACK_APP_TOKEN is not set" in capsys.readouterr().out
