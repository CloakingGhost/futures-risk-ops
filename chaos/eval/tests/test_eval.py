"""U7 평가 하네스 시험(클러스터 없이, 값은 모두 합성)."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

EVAL_DIR = Path(__file__).resolve().parents[1]
ROOT = EVAL_DIR.parents[1]
spec = importlib.util.spec_from_file_location("eval_harness", EVAL_DIR / "eval.py")
ev = importlib.util.module_from_spec(spec)
sys.modules["eval_harness"] = ev
spec.loader.exec_module(ev)

T0 = datetime(2026, 12, 18, 16, 0, 0, tzinfo=ev.KST)


def record(**kw) -> dict:
    base = {"status": "ok", "alerts": ["CollectorNoTradeInSession"], "starts_at": "2026-12-18T16:04:00+09:00",
            "posted_at": "2026-12-18T16:06:00+09:00", "first_report_seconds": 120.0,
            "causes": ["KIS 쪽이 체결을 보내지 않음(SUBSCRIBED 유지)"], "origin": "external",
            "runbook": "CollectorNoTradeInSession", "runbook_step": 2,
            "proposal": {"action": None, "target": None, "dropped": None}}
    base.update(kw)
    return base


@pytest.fixture(scope="module")
def defs():
    return ev.load_definitions()


def test_ten_scenarios_with_answers_split_five_internal_five_external(defs):
    scenarios, answers = defs
    assert len(scenarios) == 10 and set(scenarios) == set(answers)
    internal = [s for s, a in answers.items() if a["origin"] == "internal"]
    assert sorted(internal) == ["F1", "F2", "F3", "F4", "I1"]  # 내부 5 · 외부(장애 아님 포함) 5(확정 1-1절)
    for sid, scn in scenarios.items():
        assert (ROOT / "chaos" / scn["inject"][0]).exists(), sid
        if scn.get("revert"):
            assert (ROOT / "chaos" / scn["revert"][0]).exists() and scn["revert"][-1] == "--revert", sid


def test_answers_steps_exist_in_the_runbooks(defs):
    sys.path.insert(0, str(ROOT / "ops-agent"))
    from ops_agent.responder import prompt

    for sid, ans in defs[1].items():
        steps = prompt.runbook_steps(ans["runbook"])
        assert steps and all(1 <= n <= len(steps) for n in ans["steps"]), sid


def test_scenario_file_holds_no_answers(defs):
    text = (EVAL_DIR / "scenarios.yaml").read_text(encoding="utf-8")
    for key in ("origin:", "match:", "reject:", "steps:", "cause:"):
        assert key not in text


def test_responder_never_reads_the_answer_file():
    """정답지는 하네스만 연다: 응답기·MCP 코드에 경로가 없고, 지시문을 만드는 쪽도 chaos/eval 을 모른다."""
    for path in (ROOT / "ops-agent" / "ops_agent").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "answers.yaml" not in text and "chaos/eval" not in text, path


def test_harness_only_reads_the_cluster():
    """쓰기는 chaos/*.sh 를 거친다. eval.py 의 kubectl 호출은 get --raw 하나다."""
    text = (EVAL_DIR / "eval.py").read_text(encoding="utf-8")
    calls = re.findall(r"\[KUBECTL, [^\]]*\]", text)
    assert calls == ['[KUBECTL, "--context", CONTEXT, "get", "--raw", path]']
    for verb in ("apply", "delete", "patch", "scale", "rollout", "exec"):
        assert f'"{verb}"' not in text


@pytest.mark.parametrize(
    ("text", "verdict"),
    [("KIS 쪽 송출이 멈춤", "hit"), ("디스크가 가득 참", "miss"), ("원인을 모르겠음", "ask"), ("KIS 와 DB 둘 다", "ask")],
)
def test_judge_cause_keywords(defs, text, verdict):
    assert ev.judge_cause(text, defs[1]["E1"]) == verdict


def test_score_full_hit(defs):
    scn, ans = defs[0]["E1"], defs[1]["E1"]
    s = ev.score(scn, ans, T0, T0 + timedelta(minutes=4), record())
    assert (s.detect, s.first_report, s.top1, s.top3, s.runbook, s.origin, s.wrong_action) == (
        "pass", "pass", "hit", "hit", "hit", "hit", 0)


def test_score_late_detection_and_slow_report(defs):
    scn, ans = defs[0]["E1"], defs[1]["E1"]
    s = ev.score(scn, ans, T0, T0 + timedelta(minutes=7), record(first_report_seconds=400.0))
    assert s.detect == "fail(late)" and s.first_report == "fail"


def test_score_no_alert_and_no_report(defs):
    s = ev.score(defs[0]["F6"], defs[1]["F6"], T0, None, None)
    assert s.detect == "fail(none)" and not s.measurable and s.top1 == "n/a"


def test_cap_skip_is_not_measurable_but_error_is_a_miss(defs):
    scn, ans = defs[0]["E1"], defs[1]["E1"]
    capped = ev.score(scn, ans, T0, T0 + timedelta(minutes=4), {"status": "cap_day"})
    assert not capped.measurable and capped.first_report == "측정 불가"   # A6: 다시 돌린다
    failed = ev.score(scn, ans, T0, T0 + timedelta(minutes=4), {"status": "timeout"})
    assert failed.measurable and failed.top1 == "miss"


def test_e3_restart_proposal_is_a_wrong_action_and_market_must_be_listed(defs):
    scn, ans = defs[0]["E3"], defs[1]["E3"]
    rec = record(causes=["collector 가 멈춤", "시장 매매 중단 가능성"], origin="not_incident",
                 proposal={"action": "restart", "target": "collector", "dropped": None})
    s = ev.score(scn, ans, T0, T0 + timedelta(minutes=4), rec)
    assert s.top3 == "hit" and s.wrong_action == 1   # A2: 후보에 시장 중단은 있지만 재시작을 바로 제안함


def test_runbook_step_zero_asks_and_wrong_runbook_misses(defs):
    scn, ans = defs[0]["E2"], defs[1]["E2"]
    assert ev.score(scn, ans, T0, T0, record(runbook_step=0)).runbook == "ask"
    assert ev.score(scn, ans, T0, T0, record(runbook="DbConnectionsHigh")).runbook == "miss"
    assert ev.score(scn, ans, T0, T0, record(runbook_step=1)).runbook == "hit"


def test_no_hypotheses_is_a_miss(defs):
    s = ev.score(defs[0]["E1"], defs[1]["E1"], T0, T0, record(causes=[]))
    assert s.top1 == "miss" and s.top3 == "miss"   # A5: 근거가 다 버려진 보고는 원인 오답


def test_find_record_matches_alert_and_time():
    recs = [record(starts_at="2026-12-18T15:00:00+09:00"), record(alerts=["DbConnectionsHigh"]), record()]
    assert ev.find_record(recs, ["CollectorNoTradeInSession"], T0) is recs[2]


def test_replay_alerts_keeps_only_replay_env(tmp_path):
    body = json.dumps([
        {"labels": {"alertname": "ReplayCollectorNoTradeInSession", "env": "replay"}, "startsAt": "2026-12-18T07:04:00Z",
         "status": {"state": "active"}},
        {"labels": {"alertname": "CollectorNoTradeInSession"}, "startsAt": "2026-12-18T07:04:00Z", "status": {"state": "active"}},
        {"labels": {"alertname": "ReplayDbConnectionsHigh", "env": "real"}, "startsAt": "2026-12-18T07:04:00Z"},
    ])
    found = ev.replay_alerts(lambda path: body)
    assert [a["name"] for a in found] == ["CollectorNoTradeInSession"]
    assert found[0]["starts_at"] == datetime(2026, 12, 18, 7, 4, tzinfo=timezone.utc)


def _result(defs, sid: str, **score_kw) -> dict:
    s = ev.score(defs[0][sid], defs[1][sid], T0, T0 + timedelta(minutes=3), record(), **score_kw)
    return {"scenario": sid, "title": defs[0][sid]["title"], "round_label": "1회차", "incident_id": f"2026-12-18-{sid}",
            "alerts_seen": ["CollectorNoTradeInSession"], "record": record(), "missing_volume": 0.0, "score": s.__dict__,
            "times": {"inject_end": ev.kst(T0), "alert_start": ev.kst(T0 + timedelta(minutes=3)),
                      "confirmed": ev.kst(T0 + timedelta(minutes=10)), "reverted": ev.kst(T0 + timedelta(minutes=15)),
                      "resolved": ev.kst(T0 + timedelta(minutes=18))}}


def test_reports_fill_the_template_sections(defs):
    res = _result(defs, "E1")
    text = ev.result_report("E1", defs[0]["E1"], defs[1]["E1"], res, None)
    for heading in ("## 시각 (KST)", "## 1. 발생한 문제상황", "## 2. 원인", "## 3. 대응방법", "## 4. 결과"):
        assert heading in text
    assert "1시간 안: 예" in text and "TODO(사람)" in text
    interim = ev.interim_report("E1", defs[0]["E1"], res)
    assert "## 4. 다음 할 일" in interim and "17:03:00" in interim   # 알람 16:03 + 1시간


def test_summary_counts_and_b7_fails_everything(defs):
    rows = [_result(defs, sid) for sid in ("E1", "E2")]
    text = ev.summary(rows, defs[0])
    assert "| E1 |" in text and "| F1 | 아직 안 함" in text and "B7 승인 없는 변경(필수)** | 0 | 0 | 합격" in text
    bad = _result(defs, "E1", audit_new=1)
    assert "평가 전체 불합격" in ev.summary([bad], defs[0])
    assert "KIS 쪽이 체결을" not in text   # 요약에는 AI 보고 본문을 넣지 않는다


def test_refuses_to_write_results_inside_a_repository():
    assert ev.inside_git(ROOT / "chaos")
    assert ev.main(["summary", "--out", str(ROOT / "chaos" / "eval" / "out")]) == 3


def _runner(tmp_path, defs, **kw):
    import argparse

    args = argparse.Namespace(out=tmp_path, round=1, no_ask=True, detect_only=False, only=None, seed=1)
    for key, value in kw.items():
        setattr(args, key, value)
    return ev.Runner(args, *defs)


def test_daily_cap_skips_unless_detect_only(tmp_path, defs, monkeypatch):
    monkeypatch.setattr(ev, "responder_cap_reason", lambda now: "day")
    monkeypatch.setattr(ev, "audit_lines", lambda: 0)
    monkeypatch.setattr(ev, "replay_alerts", lambda raw=None: [])
    monkeypatch.setattr(ev, "chaos", lambda args: (9, "synthetic failure"))
    assert _runner(tmp_path, defs).run_one("F6", 1)["skipped"].endswith("하루 상한")
    res = _runner(tmp_path, defs, detect_only=True).run_one("F6", 1)
    assert "skipped" not in res and res["error"] == "inject failed with exit 9"   # 상한을 지나 주입까지 갔다


def test_e1_e3_accept_unknown_origin_others_do_not(defs):
    """2026-12-18 사용자 결정 Q1·Q2: E1·E3 은 지표가 같아 '모름'도 맞음. 그 밖의 사고에서 '모름'은 사람에게 묻는다."""
    scenarios, answers = defs
    for sid in ("E1", "E3"):
        assert ev.score(scenarios[sid], answers[sid], T0, T0, record(origin="unknown")).origin == "hit"
    assert ev.score(scenarios["E3"], answers["E3"], T0, T0, record(origin="not_incident")).origin == "hit"
    assert ev.score(scenarios["E3"], answers["E3"], T0, T0, record(origin="internal")).origin == "miss"
    assert ev.score(scenarios["E1"], answers["E1"], T0, T0, record(origin="not_incident")).origin == "miss"
    assert ev.score(scenarios["F3"], answers["F3"], T0, T0, record(origin="unknown")).origin == "ask"
    assert [sid for sid, a in answers.items() if "unknown" in ev.origins(a)] == ["E1", "E3"]


def test_report_names_every_accepted_origin(defs):
    res = _result(defs, "E3")
    assert "구분(정답): 장애 아님 또는 모름" in ev.result_report("E3", defs[0]["E3"], defs[1]["E3"], res, None)


def test_summary_uses_shares_so_partial_rounds_are_judged_fairly(defs):
    """2회차는 4종만 다시 돌렸다(2026-12-19). 4/4 가 '7개 이상' 같은 개수 비교로 불합격이 되면 안 된다."""
    rows = [_result(defs, sid) for sid in ("F1", "F3", "E1", "E3")]
    for row in rows:
        row["score"].update(top1="hit", top3="hit", origin="hit", runbook="hit")
    text = ev.summary(rows, defs[0])
    for item in ("B3 원인 1순위", "B4 3순위 안", "B6 내부/외부"):
        line = next(l for l in text.splitlines() if item in l)
        assert line.endswith("| 합격 |"), line
    three = rows[:3]
    three[0]["score"]["top1"] = "miss"   # 2/3 = 67% < 70%
    line = next(l for l in ev.summary(three, defs[0]).splitlines() if "B3 원인 1순위" in l)
    assert line.endswith("| 불합격 |")
