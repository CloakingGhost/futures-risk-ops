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
        "message": {"bot_id": "BFAKE00001", "ts": "1765500000.000001"},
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
    assert (click.who.kind, click.who.user, click.who.channel, click.who.bot_id, click.who.message_ts) == (
        "slack", "UFAKE00001", "CFAKE00001", "BFAKE00001", "1765500000.000001")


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


# ---- 실행기용 Slack: 승인 메시지, 클릭 → 실행기 ----
from actions_support import SLACK, World  # noqa: E402

from ops_agent.actions.facts import Facts  # noqa: E402


class RecordingWeb(FakeWeb):
    def __init__(self) -> None:
        super().__init__()
        self.count = 0

    def chat_postMessage(self, **kwargs: Any) -> dict[str, Any]:  # noqa: N802
        self.count += 1
        self.posts.append(kwargs)
        return {"ok": True, "ts": f"1765500000.{self.count:06d}"}


def _slack_world(tmp_path, **facts_changes):  # noqa: ANN001, ANN003, ANN202
    world = World(tmp_path)
    web = RecordingWeb()
    world.daemon.notifier = slack_app.SlackNotifier(web, SLACK.channel)
    return world, web


def _click(world, web, request_id: str, kind: str = "approve", **changes: Any) -> dict[str, Any]:  # noqa: ANN001
    stored = world.store.load(request_id)
    ts = stored[1]["ts"] if stored and stored[1] else ""
    payload = _payload(container={"message_ts": ts}, message={"bot_id": SLACK.bot_id, "ts": ts},
                       actions=[{"action_id": kind, "value": f"{kind}:{request_id}"}])
    payload.update(changes)
    return payload


def test_request_message_shows_executor_values_buttons_and_escapes_text(tmp_path):
    world, web = _slack_world(tmp_path)
    request = world.daemon.propose({"action": "restart", "target": "collector", "why": "<!channel> 체결 끊김 & 확인",
                                    "alerts": ["CollectorNoTradeInSession"]}, "ai:run-1")
    post = web.posts[-1]
    text = post["blocks"][0]["text"]["text"]
    assert "[조치 요청] collector 재시작" in text and request.id in text and "AI 제안" in text
    assert "지금 값(실행기가 읽음)" in text and "마지막 체결" in text
    assert "<!channel>" not in text and "&lt;" in text
    assert "토큰" in text  # 접근 토큰 발급 예상 줄
    buttons_ = post["blocks"][1]["elements"]
    assert [b["value"] for b in buttons_] == [f"approve:{request.id}", f"reject:{request.id}", f"stop:{request.id}"]
    assert "confirm" in buttons_[0] and "confirm" in buttons_[2]  # collector 승인·긴급 중단은 확인 대화상자


def test_drill_message_is_marked_and_has_no_collector_confirm(tmp_path):
    world, web = _slack_world(tmp_path)
    world.propose("restart", "collector", drill=True)
    post = web.posts[-1]
    assert "dry-run" in post["blocks"][0]["text"]["text"]
    assert "confirm" not in post["blocks"][1]["elements"][0]


def test_click_on_the_posted_message_runs_and_updates_it(tmp_path):
    world, web = _slack_world(tmp_path)
    request = world.propose()
    assert slack_app.dispatch_click(world.daemon, _click(world, web, request.id)) == "verified"
    assert len(world.write.calls) == 1
    update = web.updates[-1]
    assert update["ts"] == world.store.load(request.id)[1]["ts"]
    assert "감사 #" in update["text"] and "확인됨" in update["text"]
    assert "actions" not in [block["type"] for block in update["blocks"]]  # 버튼이 사라진다


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"user": {"id": "UFAKE99999"}}, "not_approver"),
        ({"channel": {"id": "CFAKE99999"}}, "wrong_channel"),
        ({"message": {"bot_id": "BFAKE99999", "ts": "x"}}, "wrong_message"),
    ],
)
def test_clicks_from_others_are_refused(tmp_path, changes, reason):
    world, web = _slack_world(tmp_path)
    request = world.propose()
    assert slack_app.dispatch_click(world.daemon, _click(world, web, request.id, **changes)) == "denied"
    assert world.audit.lines()[-1]["detail"]["reason"] == reason
    assert world.write.calls == []


def test_fake_message_with_a_copied_button_value_is_refused(tmp_path):
    """봇 토큰이 새어 같은 버튼 값을 단 가짜 메시지를 올려도: 그 메시지 ts 는 실행기가 올린 것이 아니다."""
    world, web = _slack_world(tmp_path)
    request = world.propose()
    payload = _click(world, web, request.id)
    payload["container"] = {"message_ts": "1765599999.000001"}
    assert slack_app.dispatch_click(world.daemon, payload) == "denied"
    assert world.write.calls == []


def test_reject_and_stop_buttons(tmp_path):
    world, web = _slack_world(tmp_path)
    first, second = world.propose(), world.propose()
    assert slack_app.dispatch_click(world.daemon, _click(world, web, first.id, "reject")) == "rejected"
    assert slack_app.dispatch_click(world.daemon, _click(world, web, second.id, "stop")) == "stopped"
    assert world.store.kill_engaged()
    assert world.events(second.id)[-1] == "cancelled"
    assert any("긴급 중단" in post.get("text", "") for post in web.posts)


@pytest.mark.parametrize("value", ["approve:../../x", "run:a1b2c3d4", "approve:A1B2C3D4", ""])
def test_unknown_button_values_are_ignored(tmp_path, value):
    world, web = _slack_world(tmp_path)
    payload = _payload(actions=[{"value": value}])
    assert slack_app.dispatch_click(world.daemon, payload) == "ignored"


def test_slack_failures_do_not_stop_the_daemon(tmp_path):
    class BrokenWeb(FakeWeb):
        def chat_postMessage(self, **kwargs: Any) -> dict[str, Any]:  # noqa: N802
            raise RuntimeError("network down")

        def chat_update(self, **kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("network down")

    world = World(tmp_path)
    world.daemon.notifier = slack_app.SlackNotifier(BrokenWeb(), SLACK.channel)
    request = world.propose()
    assert world.events(request.id) == ["requested"]  # posted 없음
    assert world.daemon.approve(request.id, world.cli()).status == "verified"  # CLI 로는 된다


def test_receiver_acks_every_envelope_and_queues_clicks():
    socket = FakeSocket(FakeWeb(), None)
    acks: list[str] = []
    receiver = slack_app.SlackReceiver(socket, ack=lambda client, envelope_id: acks.append(envelope_id))
    for envelope in (_envelope(_payload()), _envelope({}, kind="hello"), _envelope(_payload())):
        socket.socket_mode_request_listeners[0](socket, envelope)
    assert len(acks) == 3 and len(receiver.drain()) == 2 and receiver.drain() == []


def test_facts_line_says_unknown_when_values_are_missing(tmp_path):
    world = World(tmp_path)
    request = world.propose("restart", "collector")
    line = slack_app.facts_line(request, Facts(read_at=world.clock()))
    assert line.count("모름") == 5
