"""종료 보고(2026-12-19 사용자 요청): 조사했던 알람이 모두 풀리면 무슨 일이 있었는지 한 번 더 올린다.

모델을 부르지 않는다. 이미 남은 기록(조사 기록, 실행기 감사 로그)의 시각과 문장만 모은 '초안'이고, 확정 원인·영향·재발 방지는 사람이 채운다.
- 풀림 판정: 알람이 CLOSE_SECONDS 동안 목록에 없을 때. 읽기에 실패한 때는 세지 않는다(Responder.handle 이 불리지 않는다).
- 알람이 풀린 것이 복구와 같지는 않다(장이 끝나도 풀린다). 보고에 그렇게 적는다.
- 승인한 조치는 감사 로그를 읽기만 해서 찾는다. 같은 구역(실데이터 | 연습)의 진짜 실행만 넣는다.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ops_agent.actions.model import ACTIONS
from ops_agent.common import KST
from ops_agent.responder.poll import Alert
from ops_agent.responder.slack import MAX_CHARS, ORIGIN_KO, escape, runbook_link

# Prometheus 는 울리는 알람을 1분마다 다시 보낸다(기본 resend-delay). Alertmanager 가 다시 떠서 목록이 잠깐 빈 것을 풀림으로 보지 않게
# 그보다 15초 길게 본다(폴링은 10초)
CLOSE_SECONDS = 75
RESULT_KO = {"verified": "실행 뒤 정상 확인됨", "verify_timeout": "실행했지만 제한 시간 안에 정상 확인 안 됨", "failed": "실행 실패"}
FOOTER = "_기록으로 자동으로 만든 초안이다. 알람이 풀린 것이 복구와 같지는 않다(장이 끝나도 풀린다). 사람이 확인하고 채운다._"


def opened(alerts: tuple[Alert, ...], record: dict[str, Any]) -> dict[str, Any]:
    """조사가 끝났을 때 상태 파일에 적어 둘 것. 문장은 AI 의 첫 원인 후보 하나뿐이다."""
    causes = record.get("causes") or []
    return {
        "keys": [alert.key for alert in alerts],
        "alerts": record["alerts"],
        "drill": record["drill"],
        "starts_at": record["starts_at"],
        "posted_at": record.get("posted_at"),
        "status": record["status"],
        "cause": causes[0] if causes else "",
        "origin": record.get("origin", "unknown"),
        "runbook": record.get("runbook", ""),
        "runbook_step": record.get("runbook_step", 0),
        "gone_since": None,
    }


def due(item: dict[str, Any], firing: set[str], now: datetime) -> bool:
    """풀린 지 CLOSE_SECONDS 가 지났나. 처음 안 보인 때를 item 에 적고, 다시 울리면 지운다."""
    if firing & set(item["keys"]):
        item["gone_since"] = None
        return False
    if item["gone_since"] is None:
        item["gone_since"] = now.isoformat()
    return now - datetime.fromisoformat(item["gone_since"]) >= timedelta(seconds=CLOSE_SECONDS)


def executions(audit_dir: Path | None, env: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
    """그 사이에 그 구역에서 승인받아 실행한 조치(dry-run 빼고). 읽지 못한 줄은 건너뛴다(체인 검증은 실행기 몫)."""
    if audit_dir is None:
        return []
    approved: dict[str, datetime] = {}
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(audit_dir.glob("audit-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
                at, event, rid = datetime.fromisoformat(item["ts"]), item["event"], item.get("request_id")
            except (ValueError, KeyError, TypeError):
                continue
            detail = item.get("detail") if isinstance(item.get("detail"), dict) else {}
            if event == "approved":
                approved[rid] = at
            elif event == "executing" and not detail.get("dry_run") and detail.get("env", "real") == env and start <= at <= end:
                found[rid] = {"request_id": rid, "action": detail.get("action"), "target": detail.get("target"),
                              "approved_at": approved.get(rid), "at": at, "result": "", "done_at": None}
            elif rid in found and event in RESULT_KO:
                found[rid].update(result=event, done_at=at)
    return [item for item in found.values() if (item["action"], item["target"]) in ACTIONS]


def _clock(moment: datetime) -> str:
    return moment.astimezone(KST).strftime("%H:%M:%S")


def _span(start: datetime, end: datetime) -> str:
    minutes, seconds = divmod(int((end - start).total_seconds()), 60)
    return f"{minutes}분 {seconds}초" if minutes else f"{seconds}초"


def report(item: dict[str, Any], done: list[dict[str, Any]], runbook_base: str) -> str:
    start, gone = datetime.fromisoformat(item["starts_at"]), datetime.fromisoformat(item["gone_since"])
    events: list[tuple[datetime, str]] = [(start, "알람이 울림")]
    if item["posted_at"]:
        posted = datetime.fromisoformat(item["posted_at"])
        what = "AI 첫 보고" if item["status"] == "ok" else "AI 분석 실패 안내"
        events.append((posted, f"{what}(알람 뒤 {_span(start, posted)})"))
    for act in done:
        label = ACTIONS[(act["action"], act["target"])].label
        if act["approved_at"]:
            events.append((act["approved_at"], f"사람이 승인: {label}(요청 `{act['request_id']}`)"))
        if act["done_at"]:
            events.append((act["done_at"], f"{RESULT_KO[act['result']]}: {label}"))
    events.append((gone, f"알람이 풀림(알람 뒤 {_span(start, gone)})"))
    events.sort(key=lambda pair: pair[0])
    drill = " [시험]" if item["drill"] else ""
    lines = [
        f"[종료 보고]{drill} {escape(', '.join(item['alerts']))} {start.astimezone(KST):%m-%d %H:%M:%S} KST",
        f"*결과* 알람이 모두 풀렸다. 걸린 시간 {_span(start, gone)}",
        "*시간 순서*",
        *(f"• {_clock(at)} {text}" for at, text in events),
        f"*AI 가 본 원인(1순위)* {escape(item['cause']) or '근거 있는 원인 후보 없음'}",
        f"*구분* {ORIGIN_KO.get(item['origin'], '모름')}",
        f"*승인받아 실행한 조치* {len(done)}건" + ("" if done else "(저절로 풀렸거나 사람이 직접 고쳤다)"),
        f"*런북* {runbook_link(runbook_base, item['runbook'])}" + (f" 조치 {item['runbook_step']}" if item["runbook_step"] else ""),
        "*사람이 채울 것* 확정 원인, 영향(빠진 체결), 재발 방지",
        FOOTER,
    ]
    return "\n".join(lines)[:MAX_CHARS]
