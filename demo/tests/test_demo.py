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

def test_six_steps_fill_in_order():
    clock, world, engine = make()
    advance(clock, engine, 9)
    assert states(engine) == ["wait"] * 6
    engine.inject("I1")
    assert states(engine) == ["done", "active", "wait", "wait", "wait", "wait"]
    advance(clock, engine, 12)
    assert states(engine)[:3] == ["done", "done", "active"]
    advance(clock, engine, 9)
    assert states(engine) == ["done", "done", "done", "turn", "turn", "done"]
    shot = engine.snapshot()
    assert shot["proposal"] == {"text": "collector 멈춤", "can_request": True}
    assert shot["steps"][1]["seconds"] == 8
    assert {r["label"]: r["verdict"] for r in shot["score"]} == {
        "탐지 시간": "pass", "첫 보고 시간": "pass", "원인 1순위": "hit", "런북 단계": "hit", "내부·외부 구분": "hit", "승인 없는 변경": "pass"}
    engine.request_approval()
    assert world.asked[0].startswith("[연습용] ")      # 실 채널 #approvals 에 올라가므로 연습임을 먼저 적는다
    advance(clock, engine, 3)
    assert "승인 기다림" in engine.snapshot()["steps"][3]["text"]
    advance(clock, engine, 6)
    assert states(engine)[3] == "done"
    assert states(engine)[4] == "turn"            # 승인만으로는 복구되지 않는다(시험 요청)
    engine.revert()
    advance(clock, engine, 12)
    assert states(engine) == ["done"] * 6
    assert engine.run.resolved > engine.run.reverted
    waited = (engine.run.resolved - engine.run.revert_start).total_seconds()
    assert engine.snapshot()["steps"][4]["seconds"] == waited      # 버튼을 누른 때부터 잰다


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
    run = pipeline.Run("demo-1", "I1", Clock().now, record={
        "status": "ok", "proposal": {"action": "stop", "target": "collector", "dropped": "no_evidence"}})
    assert run.proposal is None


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
    clock, _, engine = make()
    engine.poll()
    engine.inject("I1")
    with pytest.raises(Refused, match="복구해야"):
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
        engine.inject("F4; rm -rf /")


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


# ---- 승인 요청은 언제나 시험, 실 네임스페이스 쓰기 없음

def test_propose_is_always_drill(monkeypatch):
    seen = []

    class Done:
        returncode = 0

    monkeypatch.setattr(world_mod.subprocess, "run", lambda argv, **kw: seen.append(argv) or Done())
    assert RealWorld.propose(object(), "stop", "collector", "x")
    assert seen[0][1:] == ["-m", "ops_agent.actions", "propose", "stop", "collector", "--reason", "x", "--drill"]


def test_request_ignores_real_requests(tmp_path, monkeypatch):
    from ops_agent.actions.model import build_request
    from ops_agent.actions.store import Store
    monkeypatch.setattr(world_mod, "default_data_dir", lambda: tmp_path)
    proposal = {"action": "restart", "target": "risk", "why": "[데모 demo-1]"}
    Store(tmp_path).save(build_request({**proposal, "drill": False}, origin="cli:x", now=Clock().now, expiry_seconds=600))
    assert RealWorld.request(RealWorld.__new__(RealWorld), "demo-1") is None
    drill = build_request({**proposal, "drill": True}, origin="cli:x", now=Clock().now, expiry_seconds=600)
    Store(tmp_path).save(drill)
    assert RealWorld.request(RealWorld.__new__(RealWorld), "demo-1") == (drill.id, "", "")


def test_code_has_no_write_to_the_real_namespace():
    code = "\n".join(p.read_text(encoding="utf-8") for p in [*DEMO.glob("*.py"), DEMO / "run.sh"])
    assert not re.search(r"""["']margin-watch["']""", code)
    assert "run_kubectl_operator" not in code
    for verb in ("apply", "patch", "delete", "scale", "exec", "rollout", "annotate"):
        assert not re.search(rf"""["']{verb}["']""", code), verb
    assert code.count("subprocess.run(") == 2      # 연습 구역 읽기, 시험 요청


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
    assert call(server, "POST", "/inject/F4", **token)[0] == 404
    assert call(server, "POST", "/inject/I1", **token)[0] == 202
    status, body, _ = call(server, "POST", "/inject/I1", **token)
    assert status == 409 and "복구해야" in json.loads(body)["error"]


def test_page_never_builds_html_from_data():
    page = (DEMO / "static" / "index.html").read_text(encoding="utf-8")
    for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert word not in page
    assert " style=" not in page          # CSP 가 막는 인라인 스타일
