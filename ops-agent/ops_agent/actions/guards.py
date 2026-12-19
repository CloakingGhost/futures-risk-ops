"""실행 직전 가드(U5 계획 5-6). 하나라도 걸리면 거절 이유('guard:<이름>')를 돌려준다.

중단·만료·한 번만·승인자는 executor/service 가 먼저 본다. 여기는 시간·횟수·collector 조건이다.
횟수는 감사 로그의 'executing' 줄(시험 요청의 dry-run 은 빼고)로 센다. 날짜는 KST.
연습 구역 요청은 횟수를 따로 센다(연습이 실데이터의 하루 횟수를 쓰지 않게). KIS 와 얽힌 가드 둘(평일 15:55~16:10, collector 하루 1회)은
연습 구역에 걸지 않는다: 그 collector 는 KIS 에 붙지 않아 일봉도 접근 토큰도 없다.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from ops_agent.actions.config import Config
from ops_agent.actions.facts import Facts
from ops_agent.actions.model import ACTIONS, Request
from ops_agent.common import KST


def _executions(lines: list[dict[str, Any]], env: str) -> list[tuple[datetime, str, str]]:
    """그 구역에서 진짜 실행(dry-run 아님)한 (시각, 조치, 대상). env 칸이 없는 옛 줄은 실데이터다."""
    out = []
    for item in lines:
        detail = item.get("detail") if isinstance(item.get("detail"), dict) else {}
        if item.get("event") == "executing" and not detail.get("dry_run") and detail.get("env", "real") == env:
            out.append((datetime.fromisoformat(item["ts"]), str(detail.get("action")), str(detail.get("target"))))
    return out


def _today(moment: datetime, now: datetime) -> bool:
    return moment.astimezone(KST).date() == now.astimezone(KST).date()


def in_quiet_window(now: datetime, windows: tuple[tuple[int, int], ...]) -> bool:
    local = now.astimezone(KST)
    if local.weekday() >= 5:
        return False
    minute = local.hour * 60 + local.minute
    return any(start <= minute < end for start, end in windows)


# 멈춤을 거절하는 '받고 있음'의 기준. 실 DB 주간장 12일에서 체결 사이가 120초를 넘은 것은 18번(대부분 우리 쪽 중단·종가 단일가)
STOP_RECEIVING_SECONDS = 120


def collection_stalled(facts: Facts, cfg: Config) -> bool | None:
    """세션 중 수집이 이미 멈췄나(런북 ①: 10분 넘게 체결 없음, 또는 구독이 끊긴 채 5분). 모르면 None."""
    known = False
    if facts.last_trade_age_seconds is not None:
        known = True
        if facts.last_trade_age_seconds >= cfg.stalled_trade_seconds:
            return True
    if facts.not_subscribed_seconds is not None:
        known = True
        if facts.not_subscribed_seconds >= cfg.not_subscribed_seconds:
            return True
    return False if known else None


def check(request: Request, now: datetime, facts: Facts, lines: list[dict[str, Any]], cfg: Config) -> str | None:
    """None 이면 통과. 시험 요청(dry-run)도 같은 가드를 지난다(가드 동작까지 시험하려고). 횟수에는 세지 않는다."""
    key = (request.action, request.target)
    if key not in ACTIONS:
        return "guard:not_allowed"
    done = _executions(lines, request.env)
    uses_kis = request.env == "real"
    if sum(1 for at, _, _ in done if _today(at, now)) >= cfg.max_per_day:
        return "guard:daily_cap"

    if key == ("restart", "risk"):
        today = [at for at, action, target in done if (action, target) == key and _today(at, now)]
        if len(today) >= cfg.risk_restarts_per_day:
            return "guard:risk_daily_cap"
        if today and now - max(today) < timedelta(minutes=cfg.risk_restart_interval_minutes):
            return "guard:risk_interval"
        return None

    # 여기부터 collector
    if not cfg.collector_actions_enabled:
        return "guard:collector_disabled"
    if uses_kis and in_quiet_window(now, cfg.quiet_windows):
        return "guard:quiet_window"
    # 되살림은 collector 가 0대일 때라 collector 지표(세션·종가 단일가)가 없다. 그 값을 요구하지 않고 파드 수와 하루 상한만 본다
    if key != ("start", "collector"):
        if facts.session_open is None or facts.closing_auction is None:
            return "guard:facts_unavailable"
        if facts.closing_auction:
            return "guard:closing_auction"
    if uses_kis and ACTIONS[key].starts_collector:
        starts = sum(1 for at, action, target in done if ACTIONS.get((action, target)) and
                     ACTIONS[(action, target)].starts_collector and _today(at, now))
        if starts >= cfg.collector_starts_per_day:
            return "guard:collector_daily_start"

    if key == ("restart", "collector"):
        if facts.session_open:
            stalled = collection_stalled(facts, cfg)
            if stalled is None:
                return "guard:facts_unavailable"
            if not stalled:
                return "guard:collector_receiving"
        return None
    if key == ("stop", "collector"):
        if facts.collector_replicas == 0:
            return "guard:already_stopped"
        if facts.session_open:
            if facts.collector_restart_alert is None or facts.last_trade_age_seconds is None:
                return "guard:facts_unavailable"
            if not facts.collector_restart_alert:
                return "guard:collector_not_restarting"
            # 알람 ⑦ 은 마지막 재시작 뒤 30분 동안 울린다. 다시 떠서 받고 있으면 멈추지 않는다(런북 ⑦-3, 2026-12-18 Q5).
            # 마지막 체결 시각은 지표가 끊겨도 값이 시각이라 '오래됨'으로 읽힌다(구독 상태처럼 지난 1 이 남지 않는다)
            if facts.last_trade_age_seconds < STOP_RECEIVING_SECONDS:
                return "guard:collector_receiving"
        return None
    if key == ("start", "collector"):
        if facts.collector_replicas is None:
            return "guard:facts_unavailable"
        if facts.collector_replicas != 0:
            return "guard:not_stopped"
        return None
    return "guard:not_allowed"


def token_hint(facts: Facts, now: datetime) -> str:
    """승인 메시지에 보일 '새 접근토큰 발급 예상'. 발급 시각 지표가 없어 파드 시작 시각으로 추정한다(가정)."""
    if facts.collector_started_at is None:
        return "collector 시작 시각 모름 → 새 접근 토큰 발급 여부 모름"
    hours = (now - facts.collector_started_at).total_seconds() / 3600
    started = facts.collector_started_at.astimezone(KST).strftime("%H:%M")
    if hours >= 6:
        return f"collector 시작 {started}({hours:.0f}시간 전) → 새 접근 토큰 발급 예상(추정)"
    return f"collector 시작 {started}({hours:.1f}시간 전) → 6시간 안이라 같은 토큰 예상(추정)"
