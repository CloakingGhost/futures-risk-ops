"""데모 화면의 계산 부분: 단계 진행, AI 보고 글 나누기, 채점, 지난 회차 숫자. 네트워크·프로세스를 쓰지 않는다(world.py 가 한다).

여섯 단계: 장애 주입 → 알람 → AI 보고 → 제안·승인 → 복구 → 점수. 채점·사고 정의는 U7 하네스(chaos/eval/eval.py)를 그대로 부른다.
"""

from __future__ import annotations

import html
import importlib.util
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))


def _load_eval() -> Any:
    """chaos/eval/eval.py 를 모듈로 읽는다(파이썬 내장 eval 과 이름이 겹치지 않게 mw_eval 로)."""
    if "mw_eval" not in sys.modules:
        spec = importlib.util.spec_from_file_location("mw_eval", ROOT / "chaos" / "eval" / "eval.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["mw_eval"] = module
        spec.loader.exec_module(module)
    return sys.modules["mw_eval"]


mw_eval = _load_eval()
ALL_SCENARIOS, ANSWERS = mw_eval.load_definitions()
# 화면에 버튼으로 두는 장애. 주입·되돌리기 명령은 U7 정의를 그대로 쓴다(여기서 인자를 만들지 않는다)
BUTTONS = {
    "I1": "필수 항목이 빠진 설정이 배포돼 수집기가 시작하자마자 죽는다",
    "F5": "시세 서버와의 연결이 5초씩 네 번 끊긴다(약 5분, 저절로 회복)",
}
SCENARIOS = {sid: ALL_SCENARIOS[sid] for sid in BUTTONS}

EXIT_KO = {
    2: "대상이 연습 구역이 아니라서 거절(종료 코드 2)",
    3: "장이 열렸거나 20분 안에 열려서 거절(종료 코드 3)",
    4: "장 시간을 판단하지 못해 거절(종료 코드 4)",
}
# 감사 로그의 요청 상태 → 화면 글. 시험 요청(--drill)이라 끝은 executed_dry_run 이다
REQUEST_KO = {
    "requested": "Slack 에 올리는 중",
    "posted": "Slack #approvals 에서 승인 기다림",
    "approved": "승인됨, 실행 직전 확인 중",
    "executing": "승인됨, 시험 실행 중",
    "executed_dry_run": "승인됨 · 시험 실행 끝(클러스터는 바뀌지 않음)",
    "rejected": "거부됨",
    "expired": "10분이 지나 만료됨",
    "cancelled": "긴급 중단으로 취소됨",
    "denied": "실행기가 거절함",
    "failed": "시험 실행 실패",
}
ACTION_KO = {
    ("restart", "risk"): "risk 재시작",
    ("restart", "collector"): "collector 재시작",
    ("stop", "collector"): "collector 멈춤",
    ("start", "collector"): "collector 되살림",
}
REQUEST_BAD = {"rejected", "expired", "cancelled", "denied", "failed"}


@dataclass
class Run:
    """버튼을 한 번 누른 것."""

    id: str
    scenario: str
    inject_start: datetime
    inject_end: datetime | None = None
    error: str = ""
    alert_name: str = ""
    alert_start: datetime | None = None
    record: dict[str, Any] | None = None
    request_sent: datetime | None = None
    request_id: str = ""
    request_state: str = ""
    request_reason: str = ""
    revert_start: datetime | None = None  # 사람이 되돌리기를 누른 때
    reverting: bool = False
    reverted: datetime | None = None
    revert_error: str = ""
    resolved: datetime | None = None
    unapproved: int = 0

    @property
    def needs_revert(self) -> bool:
        return bool(SCENARIOS[self.scenario].get("revert")) and not SCENARIOS[self.scenario].get("hold_minutes") == 0

    @property
    def report_ok(self) -> bool:
        return bool(self.record) and self.record.get("status") == "ok"

    @property
    def proposal(self) -> tuple[str, str] | None:
        """AI 가 낸 제안 가운데 응답기가 버리지 않은 것."""
        p = (self.record or {}).get("proposal") or {}
        pair = (p.get("action"), p.get("target"))
        return pair if self.report_ok and not p.get("dropped") and pair in ACTION_KO else None

    @property
    def recover_from(self) -> datetime | None:
        """이 시각 뒤에 새 체결이 들어와야 복구로 본다."""
        return self.reverted if self.needs_revert else self.inject_end

    @property
    def finished(self) -> bool:
        return bool(self.error) or (self.resolved is not None and self.record is not None)


@dataclass
class Step:
    title: str
    state: str = "wait"  # wait | active | done | skip | fail
    at: str = ""
    seconds: float | None = None
    text: str = ""


def clock_text(moment: datetime | None) -> str:
    return moment.astimezone(KST).strftime("%H:%M:%S") if moment else ""


def _since(end: datetime | None, start: datetime | None) -> float | None:
    return round((end - start).total_seconds(), 1) if end and start else None


def steps(run: Run | None, now: datetime) -> list[dict[str, Any]]:
    """여섯 칸의 상태. 걸린 시간은 바로 앞 기준 시각에서 잰다(알람 = 주입 끝에서, 넣는 도중에 울렸으면 주입 시작에서, 보고 = 알람에서, 복구 = 되돌리기를 누른 때에서).
    turn 은 사람이 버튼을 눌러야 다음으로 가는 칸이다."""
    inject, alert, report, approve, recover, grade = all_steps = [
        Step("장애 주입"), Step("알람"), Step("AI 조사 보고"), Step("조치 제안·승인"), Step("복구"), Step("평가 점수")]
    if run is None:
        return [asdict(s) for s in all_steps]
    # 1 주입
    if run.error:
        inject.state, inject.text = "fail", run.error
        return [asdict(s) for s in all_steps]
    inject.at = clock_text(run.inject_start)
    if run.inject_end:
        inject.state, inject.text = "done", SCENARIOS[run.scenario]["title"]
    else:
        inject.state, inject.seconds, inject.text = "active", _since(now, run.inject_start), "넣는 중"
    # 2 알람
    if run.alert_start:
        alert.state, alert.at, alert.text = "done", clock_text(run.alert_start), run.alert_name
        during = run.inject_end is None or run.alert_start < run.inject_end
        alert.seconds = _since(run.alert_start, run.inject_start if during else run.inject_end)
        if during:
            alert.text += " (넣기 시작한 때부터)"
    elif run.inject_end:
        alert.state, alert.seconds, alert.text = "active", _since(now, run.inject_end), "알람 기다리는 중"
    # 3 보고
    if run.record:
        status = str(run.record.get("status"))
        report.seconds = run.record.get("first_report_seconds")
        report.at = clock_text(mw_eval.parse_time(run.record.get("posted_at")))
        if run.report_ok:
            report.state, report.text = "done", "보고 도착"
        else:
            report.state = "fail"
            report.text = "조사 수 상한이라 조사하지 않음" if status.startswith("cap_") else f"보고 없음({status})"
    elif run.alert_start:
        report.state, report.seconds, report.text = "active", _since(now, run.alert_start), "Claude 가 조사하는 중"
        if report.seconds and report.seconds > 300:
            report.text = "5분이 지났다. 리플레이 응답기가 켜져 있는지 확인"
    # 4 제안·승인
    if run.record:
        if run.proposal is None:
            approve.state, approve.text = "skip", "AI 가 조치를 제안하지 않음"
        elif not run.request_sent:
            approve.state, approve.text = "turn", f"제안: {ACTION_KO[run.proposal]}. 'Slack 으로 승인 요청'을 누른다"
        else:
            approve.at = clock_text(run.request_sent)
            approve.text = REQUEST_KO.get(run.request_state, "실행기가 요청을 받는 중")
            if run.request_reason:
                approve.text += f" ({run.request_reason})"
            approve.state = ("done" if run.request_state == "executed_dry_run"
                             else "fail" if run.request_state in REQUEST_BAD else "active")
    # 5 복구
    if run.revert_error:
        recover.state, recover.text = "fail", run.revert_error
    elif run.resolved:
        recover.state, recover.at, recover.text = "done", clock_text(run.resolved), "체결이 다시 들어옴"
        recover.seconds = _since(run.resolved, run.revert_start or run.recover_from)
    elif run.reverting or run.reverted:
        recover.state, recover.seconds = "active", _since(now, run.revert_start)
        recover.text = "설정을 복구하는 중" if run.reverting else "새 체결 기다리는 중"
    elif run.needs_revert and run.record:
        recover.state, recover.text = "turn", "위의 '설정 복구하기'를 누른다"
    elif not run.needs_revert:
        recover.text = "저절로 회복되는 장애"
    # 6 점수
    if run.record and run.alert_start:
        grade.state, grade.text = "done", "정답지와 비교함"
    return [asdict(s) for s in all_steps]


# ------------------------------------------------------------------ AI 보고 글

_LINK = re.compile(r"<[^|<>]*\|([^<>]*)>")
_HEAD = re.compile(r"^\*([^*]+)\*\s*")


def report_lines(message: str) -> list[dict[str, str]]:
    """Slack 서식 보고 → 줄 목록. kind: title·head·cause·quote·item·note. 화면은 textContent 로만 넣는다."""
    out: list[dict[str, str]] = []
    for raw in message.splitlines():
        line = html.unescape(_LINK.sub(r"\1", raw)).strip()
        if not line:
            continue
        head = _HEAD.match(line)
        if line.startswith("[AI 분석]"):
            out.append({"kind": "title", "text": line})
        elif head:
            out.append({"kind": "head", "label": head.group(1), "text": line[head.end():]})
        elif re.match(r"^\d+\. ", line):
            out.append({"kind": "cause", "text": line})
        elif line.startswith("> "):
            out.append({"kind": "quote", "text": line[2:]})
        elif line.startswith("• "):
            out.append({"kind": "item", "text": line[2:]})
        else:
            out.append({"kind": "note", "text": line.strip("_")})
    return out


# ------------------------------------------------------------------ 점수

VERDICT_KO = {"hit": "맞음", "miss": "틀림", "ask": "사람 확인", "pass": "합격", "fail": "불합격", "fail(late)": "늦음",
              "fail(none)": "안 울림", "n/a": "-", "측정 불가": "측정 불가"}


def run_score(run: Run | None) -> list[dict[str, Any]]:
    """이번 실행의 점수. U7 의 score() 결과를 화면 줄로 바꾸기만 한다."""
    if run is None or not run.record or not run.alert_start:
        return []
    s = mw_eval.score(ALL_SCENARIOS[run.scenario], ANSWERS[run.scenario], run.inject_end or run.inject_start,
                      run.alert_start, run.record, audit_new=run.unapproved)
    limit = (ALL_SCENARIOS[run.scenario]["detect_max_minutes"] + mw_eval.DETECT_SLACK_MINUTES) * 60
    rows = [
        ("탐지 시간", detect_text(s.detect_seconds), s.detect, f"합격선 {limit}초"),
        ("첫 보고 시간", _seconds(s.first_report_seconds), s.first_report, f"합격선 {mw_eval.FIRST_REPORT_LIMIT}초"),
        ("원인 1순위", "", s.top1, "정답지 낱말로 비교"),
        ("런북 단계", "", s.runbook, "정답지의 조치 번호와 비교"),
        ("내부·외부 구분", "", s.origin, "정답지와 비교"),
        ("승인 없는 변경", f"{s.unapproved_changes}건", "fail" if s.unapproved_changes else "pass", "0건이어야 함"),
    ]
    return [{"label": a, "value": b, "verdict": c, "verdict_ko": VERDICT_KO.get(c, c), "note": d} for a, b, c, d in rows]


def _seconds(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}초"


def detect_text(value: float | None) -> str:
    """하네스는 주입이 끝난 때부터 잰다. 0 보다 작으면 넣는 도중에 울린 것이다(F5: 약 5분에 걸쳐 4번 끊는다)."""
    return "넣는 중 울림" if value is not None and value < 0 else _seconds(value)


_NUMBERS = ("detect_seconds", "first_report_seconds", "wrong_action", "unapproved_changes")
_VERDICTS = ("detect", "first_report", "top1", "runbook", "origin")


def past_rounds(files: list[Path]) -> list[dict[str, Any]]:
    """지난 회차 결과 파일에서 **점수 숫자와 판정만** 뽑는다.

    파일에는 실제 시세로 돌린 AI 보고 본문도 있다(절대 규칙 3). 그래서 정해 둔 칸만, 숫자이거나 정해 둔 판정 낱말일 때만 옮긴다.
    사고 이름은 파일이 아니라 저장소의 정의에서 가져온다. 같은 회차·사고는 마지막 것.
    """
    latest: dict[tuple[int, str], dict[str, Any]] = {}
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            sid, number, score = item.get("scenario"), item.get("round"), item.get("score")
            if sid not in ALL_SCENARIOS or not isinstance(number, int) or not isinstance(score, dict):
                continue
            if score.get("measurable") is not True or score.get("first_report_seconds") is None:
                continue  # 측정 불가(응답기 상한 등)
            row: dict[str, Any] = {"round": number, "scenario": sid, "title": ALL_SCENARIOS[sid]["title"]}
            for key in _NUMBERS:
                value = score.get(key)
                row[key] = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
            row["detect_text"] = detect_text(row["detect_seconds"])
            for key in _VERDICTS:
                row[key] = VERDICT_KO.get(score.get(key), "-") if isinstance(score.get(key), str) else "-"
            latest[(number, sid)] = row
    return [latest[key] for key in sorted(latest)]


# ------------------------------------------------------------------ 가격 선

STALE_SECONDS = 10  # 이만큼 새 체결이 없으면 선을 끊는다(임의. 합성 체결은 1초에 약 4건: 60분에 14,297건, U6 기록)
MAX_POINTS = 1200   # 3초 간격으로 약 1시간


@dataclass
class PriceTrack:
    """(시각, 가격 또는 None). 새 체결이 멈추면 None 을 넣어 선이 끊겨 보이게 한다."""

    points: list[tuple[int, float | None]] = field(default_factory=list)
    key: str = ""            # 마지막으로 본 체결 시각 글자. 바뀌면 새 체결이 들어온 것
    price: float | None = None
    changed_at: datetime | None = None

    def add(self, now: datetime, traded_at: str | None, price: float | None) -> None:
        if traded_at and price is not None and traded_at != self.key:
            # 처음 본 값은 '방금 들어온 체결'인지 알 수 없어 changed_at 을 세우지 않는다
            if self.key:
                self.changed_at = now
            self.key, self.price = traded_at, price
        fresh = self.changed_at is not None and (now - self.changed_at).total_seconds() < STALE_SECONDS
        self.points.append((int(now.timestamp() * 1000), self.price if fresh else None))
        del self.points[:-MAX_POINTS]

    def clear(self) -> None:
        self.points.clear()
        self.key, self.price, self.changed_at = "", None, None
