"""데모 화면 시험. 모든 값은 합성이다."""

from __future__ import annotations

import http.client
import json
import re
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

DEMO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(DEMO), str(DEMO.parent / "ops-agent")]

import engine as engine_mod  # noqa: E402
import pipeline  # noqa: E402
import world as world_mod  # noqa: E402
from engine import Engine, Refused  # noqa: E402
from server import make_server  # noqa: E402
from world import FakeWorld, RealWorld, is_synthetic  # noqa: E402


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 20, 5, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


def make(**kwargs):
    clock = Clock()
    world = FakeWorld(clock, **kwargs)
    return clock, world, Engine(world, clock, spawn=lambda job: job())


def advance(clock: Clock, engine: Engine, seconds: int) -> None:
    for _ in range(0, seconds, 3):
        clock.now += timedelta(seconds=3)
        engine.poll()


def states(engine: Engine) -> list[str]:
    return [s["state"] for s in engine.snapshot()["steps"]]


# ---- 여섯 단계

def test_main_scene_names_the_setting_and_a_person_fixes_it():
    """D2: 승인 단계가 없다. AI 는 고칠 환경변수를 짚고, 사람이 화면 밖에서 고치면 체결이 돌아온 것을 보고 복구로 친다."""
    clock, world, engine = make()
    advance(clock, engine, 9)
    assert next(iter(pipeline.BUTTONS)) == "D2"
    engine.inject("D2")
    world.up_at = None                            # 사람이 아직 고치지 않았다
    advance(clock, engine, 24)
    shot = engine.snapshot()
    assert states(engine) == ["done", "done", "done", "done", "turn", "wait"]
    assert shot["steps"][3]["title"] == "해결 안내" and "SPRING_DATASOURCE_URL" in shot["steps"][3]["text"]
    assert shot["guide"]["setting"] == "SPRING_DATASOURCE_URL" and shot["guide"]["fix"]
    assert shot["proposal"] is None and not shot["run"]["can_revert"] and world.asked is None
    assert shot["collector"] == {"tone": "no", "text": "수집기 0/1 · 켜지지 못함"}
    for press, why in ((engine.revert, "직접 고쳐"), (engine.request_approval, "제안이 없다")):
        with pytest.raises(Refused, match=why):
            press()
    assert {r["label"]: r["verdict"] for r in shot["score"]} == {
        "탐지 시간": "pass", "첫 보고 시간": "pass", "원인 1순위": "hit", "런북 단계": "hit", "내부·외부 구분": "hit", "승인 없는 변경": "pass"}
    world.up_at = clock.now                       # 사람이 고쳤다
    advance(clock, engine, 18)
    assert states(engine)[:5] == ["done"] * 5 and "알람부터" in engine.snapshot()["steps"][4]["text"]
    advance(clock, engine, 15)
    assert states(engine) == ["done"] * 6


def test_human_fix_never_sends_an_approval_request_even_if_ai_proposes():
    run = pipeline.Run("demo-1", "D2", Clock().now, inject_end=Clock().now, alert_start=Clock().now, record={
        "status": "ok", "proposal": {"action": "stop", "target": "collector", "dropped": ""}, "manual_fix": {"setting": "", "fix": ""}})
    assert run.proposal is None and run.guide is None and not run.can_request
    assert pipeline.steps(run, Clock().now)[3]["state"] == "skip"


def test_approval_scene_recovers_by_the_approved_action_alone():
    """D1: 사람이 하는 일은 승인뿐이다. 승인하면 실행기가 정말로 켜고, 가격·알람·종료 보고가 저절로 따라온다."""
    clock, world, engine = make()
    advance(clock, engine, 9)
    assert states(engine) == ["wait"] * 6
    engine.inject("D1")
    assert states(engine) == ["done", "active", "wait", "wait", "wait", "wait"]
    advance(clock, engine, 12)
    assert states(engine)[:3] == ["done", "done", "active"]
    world.APPROVE_AFTER = 3600                   # 사람이 아직 누르지 않았다
    advance(clock, engine, 9)
    assert states(engine) == ["done", "done", "done", "turn", "wait", "wait"]
    shot = engine.snapshot()
    # 화면에서 아무것도 누르지 않아도 요청이 Slack 에 가 있고, 화면은 확인해 달라고만 한다
    assert world.asked is not None and "Slack 에 알림을 보냈으니 확인해 주세요" in shot["steps"][3]["text"]
    assert shot["proposal"] == {"text": "collector 켜기", "can_request": False, "real": True}
    with pytest.raises(Refused, match="이미 요청"):
        engine.request_approval()
    assert not shot["run"]["can_revert"]         # 사람이 치우는 버튼은 나오지 않는다
    with pytest.raises(Refused, match="승인한 조치로"):
        engine.revert()
    assert shot["steps"][1]["seconds"] == 8
    assert {r["label"]: r["verdict"] for r in shot["score"]} == {
        "탐지 시간": "pass", "첫 보고 시간": "pass", "원인 1순위": "hit", "런북 단계": "hit", "내부·외부 구분": "hit", "승인 없는 변경": "pass"}
    advance(clock, engine, 30)
    assert engine.track.points[-1][1] is None    # 승인 전에는 켜지지 않는다
    assert shot["collector"] == {"tone": "no", "text": "수집기 0/0 · 꺼짐"}
    assert world.asked[2] is False               # 시험이 아니라 진짜 실행
    world.APPROVE_AFTER = (clock.now - world.asked[1]).total_seconds()  # 지금 Slack 에서 승인
    advance(clock, engine, 18)
    assert states(engine)[:5] == ["done"] * 5 and engine.track.points[-1][1] is not None
    assert engine.run.traded_at > engine.run.approved_at
    assert engine.snapshot()["steps"][4]["seconds"] == (engine.run.traded_at - engine.run.approved_at).total_seconds()
    advance(clock, engine, 15)
    assert states(engine) == ["done"] * 6
    closing = engine.snapshot()["closing"]
    assert closing[0]["kind"] == "title" and "종료 보고" in closing[0]["text"]


def test_config_fault_is_fixed_by_a_person_and_its_request_stays_a_dry_run():
    clock, world, engine = make()
    engine.poll()
    engine.inject("I1")
    advance(clock, engine, 21)
    assert states(engine)[3:5] == ["turn", "turn"]
    assert world.asked[2] is True
    advance(clock, engine, 9)
    assert states(engine)[3:5] == ["done", "turn"]   # 시험 승인만으로는 복구되지 않는다
    engine.revert()
    advance(clock, engine, 12)
    assert engine.run.traded_at > engine.run.reverted
    advance(clock, engine, 60)
    assert states(engine) == ["done"] * 6


def test_collector_state_goes_off_starting_then_normal():
    clock, _, engine = make()
    seen = []
    engine.poll()
    engine.inject("D1")
    for _ in range(20):
        advance(clock, engine, 3)
        text = engine.snapshot()["collector"]["text"]
        if not seen or seen[-1] != text:
            seen.append(text)
    assert seen == ["수집기 0/0 · 꺼짐", "수집기 0/1 · 켜지는 중", "수집기 1/1 · 정상"]


def test_collector_state_tells_a_crash_loop_from_a_start(monkeypatch):
    run = pipeline.Run("demo-1", "I1", Clock().now)
    assert pipeline.collector_state((0, 1), run)["text"] == "수집기 0/1 · 켜지지 못함"
    run.reverted = Clock().now
    assert pipeline.collector_state((0, 1), run)["text"] == "수집기 0/1 · 켜지는 중"
    assert "읽지 못함" in pipeline.collector_state(None, None)["text"]
    real = RealWorld.__new__(RealWorld)
    asked = []
    monkeypatch.setattr(real, "_kubectl", lambda *a: asked.append(a) or '{"spec": {"replicas": 1}, "status": {}}', raising=False)
    assert real.replicas() == (0, 1) and asked[0][:3] == ("-n", "margin-watch-replay", "get")


@pytest.mark.parametrize("bad", ["expired", "rejected", "denied"])
def test_after_a_refused_request_the_person_can_ask_again_or_restore(bad):
    clock, world, engine = make()
    engine.poll()
    engine.inject("D1")
    advance(clock, engine, 21)
    first = engine.run.marker
    real = world.request
    world.request = lambda marker: ("0000fa4e", bad, "", clock.now)
    advance(clock, engine, 3)
    shot = engine.snapshot()
    assert shot["steps"][3]["state"] == "fail" and shot["proposal"]["can_request"] and shot["run"]["can_revert"]
    assert engine.run.approved_at is None and shot["steps"][4]["state"] == "turn"
    assert engine.run.marker == first            # 저절로 올리는 것은 한 번뿐이다(되풀이하지 않는다)
    world.request = real
    engine.request_approval()
    assert engine.run.marker != first and engine.run.marker in world.asked[0]
    advance(clock, engine, 18)
    assert states(engine)[3:5] == ["done", "done"]


def test_disk_fault_keeps_the_price_and_ends_when_cleared():
    clock, _, engine = make()
    advance(clock, engine, 6)
    engine.inject("F4")
    advance(clock, engine, 21)
    assert engine.track.points[-1][1] is not None
    assert states(engine)[3:5] == ["skip", "turn"] and engine.snapshot()["run"]["revert_text"] == "채운 용량 비우기"
    engine.revert()
    advance(clock, engine, 24)
    assert states(engine)[4:] == ["done", "done"]


def test_demo_scenario_has_the_same_shape_as_the_evaluation_ones():
    assert set(pipeline.RECOVERY) == set(pipeline.BUTTONS) == set(pipeline.SCENARIOS)
    assert not {"D1", "D2"} & set(pipeline.ALL_SCENARIOS)  # 평가 10종은 그대로다
    assert set(pipeline.D1) == set(pipeline.D2) == set(pipeline.ALL_SCENARIOS["I1"])
    assert set(pipeline.D1_ANSWER) == set(pipeline.D2_ANSWER) == set(pipeline.ANSWERS["I1"])
    for scn in pipeline.SCENARIOS.values():
        assert (DEMO.parent / "chaos" / scn["inject"][0]).is_file()


def test_price_line_breaks_while_collector_is_down():
    clock, _, engine = make()
    advance(clock, engine, 12)
    assert engine.track.points[-1][1] is not None
    engine.inject("I1")
    advance(clock, engine, 21)
    assert engine.track.points[-1][1] is None
    engine.revert()
    advance(clock, engine, 12)
    assert engine.track.points[-1][1] is not None


def test_first_price_is_not_counted_as_a_new_trade():
    track = pipeline.PriceTrack()
    track.add(Clock().now, "t1", 400.0)
    assert track.changed_at is None and track.points[0][1] is None


def test_no_proposal_means_no_request_button():
    clock, _, engine = make(proposes=False)
    engine.poll()
    engine.inject("I1")
    advance(clock, engine, 21)
    shot = engine.snapshot()
    assert shot["proposal"] is None and shot["steps"][3]["state"] == "skip"
    with pytest.raises(Refused):
        engine.request_approval()


def test_dropped_proposal_is_not_shown():
    run = pipeline.Run("demo-1", "D1", Clock().now, inject_end=Clock().now, record={
        "status": "ok", "proposal": {"action": "stop", "target": "collector", "dropped": "no_evidence"}})
    assert run.proposal is None and run.can_revert       # 승인할 것이 없으면 사람이 직접 켠다


def test_self_healing_fault_needs_no_revert():
    clock, _, engine = make()
    advance(clock, engine, 6)
    engine.inject("F5")
    advance(clock, engine, 24)
    assert states(engine)[4] == "done"


def test_alert_during_injection_is_not_negative():
    t = Clock().now
    run = pipeline.Run("demo-1", "F5", t, inject_end=t + timedelta(seconds=300), alert_name="CollectorReconnectsFrequent",
                       alert_start=t + timedelta(seconds=238))
    step = pipeline.steps(run, t + timedelta(seconds=301))[1]
    assert step["seconds"] == 238 and "시작한 때부터" in step["text"]
    assert pipeline.detect_text(-62.0) == "넣는 중 울림" and pipeline.detect_text(152.0) == "152초"


def test_responder_cap_is_shown_as_failure():
    run = pipeline.Run("demo-1", "I1", Clock().now, inject_end=Clock().now, alert_start=Clock().now, record={"status": "cap_hour"})
    step = pipeline.steps(run, Clock().now)[2]
    assert step["state"] == "fail" and "상한" in step["text"]


# ---- 잠금과 거절

def test_real_replay_data_locks_everything():
    clock, world, engine = make()
    engine.poll()
    engine.inject("I1")
    advance(clock, engine, 21)
    assert engine.snapshot()["report"]
    world.synthetic = lambda: False
    engine.poll()
    shot = engine.snapshot()
    assert not shot["env"]["ok"] and shot["blocked"]
    assert shot["price"]["points"] == [] and shot["price"]["last"] is None
    assert shot["report"] == [] and shot["alerts"] == [] and shot["score"] == [] and shot["proposal"] is None
    engine.run = None
    with pytest.raises(Refused):
        engine.inject("I1")


def test_unreadable_environment_locks_after_grace():
    clock, world, engine = make()
    engine.poll()

    def broken():
        raise world_mod.WorldError("x")

    world.synthetic = broken
    clock.now += timedelta(seconds=3)
    engine.poll()
    assert engine.ok
    clock.now += timedelta(seconds=engine_mod.SYNTHETIC_GRACE)
    engine.poll()
    assert not engine.ok and engine.track.points == []


@pytest.mark.parametrize("log,expected", [
    ("waiting for replay file /data/replay.csv.gz\nreplay file replay.csv.gz (synthetic), symbol A01703, speed x1\n", True),
    ("replay file replay.csv.gz, symbol A01703, speed x1\n", False),
    ("replay file replay.csv.gz (synthetic), speed x1\nreplay file replay.csv.gz, speed x1\n", False),
    ("waiting for replay file /data/(synthetic)\n", False),
    ("", False),
])
def test_is_synthetic(log, expected):
    assert is_synthetic(log) is expected


def test_replayer_still_prints_the_marker():
    source = (DEMO.parent / "replayer/src/main/java/com/futuresriskops/replayer/ReplayerMain.java").read_text(encoding="utf-8")
    assert '"replay file " + settings.file().getFileName() + (file.synthetic() ? " (synthetic)" : "")' in source


@pytest.mark.parametrize("code", [2, 3, 4, 5])
def test_script_refusal_is_shown_as_is(code):
    _, world, engine = make()
    engine.poll()
    world.chaos = lambda args: (code, "error: refused")
    engine.inject("I1")
    step = engine.snapshot()["steps"][0]
    assert step["state"] == "fail" and f"종료 코드 {code}" in step["text"]


def test_one_fault_at_a_time_and_alert_must_clear():
    clock, world, engine = make()
    # 실제 I1 은 ① '체결 없음' 알람이 먼저 난다. ⑦ 만 남은 때는 잠그지 않는다
    world.STORY = {**world.STORY, "config-break.sh": ("CollectorNoTradeInSession", "캘린더에 필수 키가 없다", "", 5)}
    engine.poll()
    engine.inject("I1")
    with pytest.raises(Refused, match="복구되지"):
        engine.inject("F5")
    advance(clock, engine, 12)
    engine.revert()
    with pytest.raises(Refused, match="이미"):
        engine.revert()
    advance(clock, engine, 3)
    with pytest.raises(Refused, match="아직 울린다"):
        engine.inject("F5")


def test_unknown_scenario_is_refused():
    _, _, engine = make()
    engine.poll()
    with pytest.raises(Refused):
        engine.inject("D1; rm -rf /")


def test_market_open_refused_by_the_real_script(tmp_path, monkeypatch):
    """진짜 chaos 스크립트 + 가짜 kubectl: 장중이면 종료 코드 3 이고 쓰기가 없다."""
    log = tmp_path / "log"
    log.write_text("", encoding="utf-8")
    monkeypatch.setenv("FAKE_LOG", log.as_posix())
    monkeypatch.setenv("KUBECTL", (DEMO.parent / "deploy/replay/tests/fake-kubectl.sh").as_posix())
    monkeypatch.setenv("CHAOS_NOW", "2026-12-15T10:00:00")
    monkeypatch.setenv("CHAOS_STATE_DIR", tmp_path.as_posix())
    _, world, engine = make()
    engine.poll()
    world.chaos = pipeline.mw_eval.chaos
    engine.inject("I1")
    assert "종료 코드 3" in engine.snapshot()["steps"][0]["text"]
    assert "get namespace" in log.read_text(encoding="utf-8")
    assert not re.search(r" (apply|exec|create|rollout|delete|patch|scale) ", log.read_text(encoding="utf-8"))


# ---- 승인 요청은 언제나 연습 구역, 실 네임스페이스 쓰기 없음

@pytest.mark.parametrize("drill", [True, False])
def test_propose_is_always_for_the_drill_zone(monkeypatch, drill):
    seen = []

    class Done:
        returncode = 0

    monkeypatch.setattr(world_mod.subprocess, "run", lambda argv, **kw: seen.append(argv) or Done())
    assert RealWorld.propose(object(), "start", "collector", "x", drill)
    assert seen[0][1:] == ["-m", "ops_agent.actions", "propose", "start", "collector", "--reason", "x", "--replay",
                           *(["--drill"] if drill else [])]


def test_demo_request_goes_through_the_executor_to_the_drill_zone_only(tmp_path, monkeypatch):
    """화면의 요청 → 받은편지함 → 승인 → 쓰기 명령까지 이어 본다(가짜 kubectl)."""
    sys.path.insert(0, str(DEMO.parent / "ops-agent" / "tests"))
    from actions_support import World, closed_market

    from ops_agent.actions import cli
    w = World(tmp_path)
    w.facts_value = closed_market(w.clock(), collector_replicas=0)
    data = w.store.data_dir
    monkeypatch.setattr(cli, "utc_now", w.clock)

    class Done:
        returncode = 0

    def run(argv, **kw):
        assert cli.main(["--data-dir", str(data), *argv[3:]], clock=w.clock) == 0
        return Done()

    monkeypatch.setattr(world_mod.subprocess, "run", run)
    monkeypatch.setattr(world_mod, "default_data_dir", lambda: data)
    real = RealWorld.__new__(RealWorld)
    assert real.propose("start", "collector", "[데모 demo-1-1] 합성", False)
    w.daemon.process_inbox()
    request_id, state, _, approved = real.request("demo-1-1")
    assert state == "posted" and approved is None and real.request("demo-1") is None
    w.daemon.approve(request_id, w.cli())
    assert real.request("demo-1-1")[1] == "verified" and real.request("demo-1-1")[3] is not None
    call, = w.write.calls
    assert call[call.index("-n") + 1] == "margin-watch-replay" and "--dry-run=server" not in call
    assert real.unapproved() == 0


def test_request_ignores_real_requests(tmp_path, monkeypatch):
    from ops_agent.actions.model import build_request
    from ops_agent.actions.store import Store
    monkeypatch.setattr(world_mod, "default_data_dir", lambda: tmp_path)
    proposal = {"action": "restart", "target": "risk", "why": "[데모 demo-1-1]"}
    Store(tmp_path).save(build_request(proposal, origin="cli:x", now=Clock().now, expiry_seconds=600))
    assert RealWorld.request(RealWorld.__new__(RealWorld), "demo-1-1") is None


def test_code_has_no_write_to_the_real_namespace():
    code = "\n".join(p.read_text(encoding="utf-8") for p in [*DEMO.glob("*.py"), DEMO / "run.sh", DEMO / "run.cmd"])
    assert not re.search(r"""["']margin-watch["']""", code)
    assert "run_kubectl_operator" not in code
    for verb in ("apply", "patch", "delete", "scale", "exec", "rollout", "annotate"):
        assert not re.search(rf"""["']{verb}["']""", code), verb
    assert code.count("subprocess.run(") == 2      # 연습 구역 읽기, 승인 요청


def test_kubectl_reads_only_the_drill_namespace(monkeypatch):
    seen = []

    class Done:
        returncode, stdout = 0, b"{}"

    monkeypatch.setattr(world_mod.subprocess, "run", lambda argv, **kw: seen.append(argv) or Done())
    real = RealWorld.__new__(RealWorld)
    real.synthetic()
    real.price()
    assert all(world_mod.REPLAY_NS == "margin-watch-replay" and "margin-watch-replay" in " ".join(a) for a in seen)
    assert [a[4] if a[4] == "get" else a[6] for a in seen] == ["logs", "get"]


def test_price_from_another_source_is_ignored(monkeypatch):
    real = RealWorld.__new__(RealWorld)
    body = {"source": "KIS", "tradedAt": "2026-12-20T00:00:00Z", "futuresPrice": 400.0}
    monkeypatch.setattr(real, "_kubectl", lambda *a: json.dumps(body))
    assert real.price() is None
    body["source"] = "REPLAY"
    assert real.price() == ("2026-12-20T00:00:00Z", 400.0)


# ---- 지난 회차는 숫자만

def test_past_rounds_take_numbers_only(tmp_path):
    secret = "PRICE-355.20"
    good = {"scenario": "I1", "round": 1, "title": secret, "record": {"message": secret, "causes": [secret]},
            "score": {"measurable": True, "detect_seconds": 152.0, "first_report_seconds": 47.5, "detect": "pass", "first_report": "pass",
                      "top1": "hit", "runbook": secret, "origin": "hit", "wrong_action": 0, "unapproved_changes": secret, "notes": [secret]}}
    skipped = {"scenario": "F6", "round": 1, "score": {"measurable": True, "first_report_seconds": None}}
    path = tmp_path / "results-round1.jsonl"
    path.write_text("\n".join([json.dumps(good), json.dumps(skipped), "not json"]), encoding="utf-8")
    rows = pipeline.past_rounds([path])
    assert len(rows) == 1 and rows[0]["detect_seconds"] == 152.0 and rows[0]["top1"] == "맞음"
    assert rows[0]["runbook"] == "-" and rows[0]["unapproved_changes"] is None
    assert secret not in json.dumps(rows, ensure_ascii=False)


def test_report_lines_unwrap_slack_format():
    lines = pipeline.report_lines("[AI 분석] X\n*요약* a &lt;b&gt;\n1. 원인\n> [k8s] 근거\n• 항목\n*런북* <https://e.invalid/x|X> 조치 2\n_끝_")
    assert [x["kind"] for x in lines] == ["title", "head", "cause", "quote", "item", "head", "note"]
    assert lines[1] == {"kind": "head", "label": "요약", "text": "a <b>"}
    assert lines[5]["text"] == "X 조치 2"


def test_report_is_redacted_again():
    clock, world, engine = make()
    engine.poll()
    engine.inject("I1")
    advance(clock, engine, 21)
    engine.run.record["message"] = "*요약* password=FAKEVALUE77"
    assert "FAKEVALUE77" not in json.dumps(engine.snapshot(), ensure_ascii=False)


def test_polling_stops_without_viewer_or_run():
    clock, _, engine = make()
    assert not engine.wanted()
    engine.snapshot()
    assert engine.wanted()
    clock.now += timedelta(seconds=31)
    assert not engine.wanted()


# ---- HTTP

@pytest.fixture
def http_server():
    _, _, engine = make()
    engine.poll()
    server = make_server(engine, 0, "FAKETOKEN01")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server, engine
    server.shutdown()
    server.server_close()


def call(server, method, path, **headers):
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, headers={"Host": f"127.0.0.1:{port}", **headers})
    answer = conn.getresponse()
    return answer.status, answer.read().decode("utf-8"), answer


def test_http_guards(http_server):
    server, engine = http_server
    token = {"X-Demo-Token": "FAKETOKEN01"}
    assert server.server_address[0] == "127.0.0.1"
    status, body, answer = call(server, "GET", "/")
    assert status == 200 and "__NONCE__" not in body and "default-src 'none'" in answer.getheader("Content-Security-Policy")
    assert call(server, "GET", "/state", Host="evil.example")[0] == 403
    assert call(server, "POST", "/inject/I1")[0] == 403
    assert call(server, "POST", "/inject/I1", **{"X-Demo-Token": "x"})[0] == 403
    assert call(server, "POST", "/inject/I1", Origin="https://evil.example", **token)[0] == 403
    assert call(server, "POST", "/inject/I1", Host="evil.example", **token)[0] == 403
    assert call(server, "GET", "/inject/I1", **token)[0] == 404
    assert engine.run is None
    assert call(server, "POST", "/inject/F6", **token)[0] == 404
    assert call(server, "POST", "/inject/I1", **token)[0] == 202
    status, body, _ = call(server, "POST", "/inject/I1", **token)
    assert status == 409 and "복구되지" in json.loads(body)["error"]


def test_page_never_builds_html_from_data():
    page = (DEMO / "static" / "index.html").read_text(encoding="utf-8")
    for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert word not in page
    assert " style=" not in page          # CSP 가 막는 인라인 스타일


def test_windows_launcher_matches_run_sh():
    text = (DEMO / "run.cmd").read_bytes()
    assert text.isascii()  # cmd 는 콘솔 코드 페이지로 읽어서 한글이 있으면 깨진다
    code = text.decode("ascii")
    assert '--project "%ROOT%\\ops-agent" python "%ROOT%\\demo\\server.py" %*' in code
    for name in ("CHAOS_BASH", "PYTHONDONTWRITEBYTECODE=1", "PYTHONUTF8=1"):
        assert name in code


def test_config_fault_shows_the_report_of_the_crash_loop_alert():
    # 실제 순서(2026-12-20 연습 구역): ① '시작하다 죽기' 알람이 먼저 울리고 응답기는 그 알람으로만 보고한다(⑦ 은 건너뛴다)
    clock, world, engine = make()
    world.STORY = {**world.STORY, "config-break.sh": ("CollectorNoTradeInSession", "캘린더에 필수 키가 없다", "", 5)}
    engine.poll()
    engine.inject("I1")
    advance(clock, engine, 21)
    assert engine.run.alert_name == "CollectorNoTradeInSession"
    assert engine.run.report_ok and states(engine)[2] == "done"


def test_leftover_restart_alert_does_not_lock_the_buttons():
    # 2026-12-20: I1 을 고친 뒤 30분 창의 ⑦ 이 남아 모든 버튼이 잠겼다
    clock, world, engine = make()
    engine.poll()
    old = {"name": "PodRestartingRepeatedly", "starts_at": clock() - timedelta(minutes=20)}
    world.alerts = lambda: [old]
    advance(clock, engine, 3)
    engine.inject("D1")
    assert engine.run.scenario == "D1" and engine.run.alert_start is None  # 옛 알람은 이번 실행의 것이 아니다


def test_other_leftover_alert_still_locks_and_no_button_needs_only_the_restart_alert():
    clock, world, engine = make()
    engine.poll()
    world.alerts = lambda: [{"name": "CollectorNoTradeInSession", "starts_at": clock()}]
    advance(clock, engine, 3)
    with pytest.raises(Refused):
        engine.inject("D1")
    for scenario in engine_mod.BUTTONS:
        assert set(pipeline.SCENARIOS[scenario]["expect"]) != {"PodRestartingRepeatedly"}, scenario

