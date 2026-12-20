"""응답기 상태 파일(state.json, 저장소 밖)과 조사 기록(runs-YYYY-MM.jsonl).

상태: 이미 본 발생(fingerprint+startsAt, 7일 보관), 조사 시작 시각(상한 계산), 안내 줄을 마지막으로 보낸 시각(종류별 시간당 1번),
종료 보고를 기다리는 알람(closing.py, 7일 보관).
응답기를 다시 켜도 이미 본 발생을 다시 조사하지 않는다.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ops_agent.common import KST

SEEN_DAYS = 7
NOTICE_EVERY = timedelta(hours=1)


def default_data_dir() -> Path:
    """%LOCALAPPDATA%\\margin-watch\\responder (Windows). 다른 OS 는 ~/.local/state/margin-watch/responder."""
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "margin-watch" / "responder"


class State:
    def __init__(self, path: Path | None) -> None:
        """path 가 None 이면 저장하지 않는다(--fixture 시험용)."""
        self.path = path
        self.seen: dict[str, str] = {}
        self.runs: list[str] = []
        self.notices: dict[str, str] = {}
        self.open: list[dict[str, Any]] = []
        if path is not None and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.seen = dict(data.get("seen", {}))
            self.runs = list(data.get("runs", []))
            self.notices = dict(data.get("notices", {}))
            self.open = list(data.get("open", []))

    # 이미 본 발생
    def is_seen(self, key: str) -> bool:
        return key in self.seen

    def mark_seen(self, keys: list[str], now: datetime) -> None:
        for key in keys:
            self.seen.setdefault(key, now.isoformat())

    # 상한
    def add_run(self, now: datetime) -> None:
        self.runs.append(now.isoformat())

    def cap_reason(self, now: datetime, per_hour: int, per_day: int) -> str | None:
        """상한에 닿았으면 'hour' 또는 'day'. 하루는 KST 날짜로 센다."""
        starts = [datetime.fromisoformat(run) for run in self.runs]
        if sum(1 for start in starts if now - start < timedelta(hours=1)) >= per_hour:
            return "hour"
        today = now.astimezone(KST).date()
        if sum(1 for start in starts if start.astimezone(KST).date() == today) >= per_day:
            return "day"
        return None

    # 안내 줄(상한·늦음·대기 초과)은 종류마다 시간당 1번
    def take_notice(self, kind: str, now: datetime) -> bool:
        last = self.notices.get(kind)
        if last is not None and now - datetime.fromisoformat(last) < NOTICE_EVERY:
            return False
        self.notices[kind] = now.isoformat()
        return True

    def prune(self, now: datetime) -> None:
        self.seen = {k: v for k, v in self.seen.items() if now - datetime.fromisoformat(v) < timedelta(days=SEEN_DAYS)}
        self.runs = [run for run in self.runs if now - datetime.fromisoformat(run) < timedelta(days=2)]
        self.open = [i for i in self.open if now - datetime.fromisoformat(i["starts_at"]) < timedelta(days=SEEN_DAYS)]

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        body = {"seen": self.seen, "runs": self.runs, "notices": self.notices, "open": self.open}
        temp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, self.path)


def append_run(data_dir: Path, record: dict[str, Any], now: datetime, kind: str = "runs") -> Path:
    """조사(runs)나 종료 보고(closed) 하나를 한 줄로 남긴다. 보고 본문이 들어 있으므로 저장소로 옮기지 않는다(절대 규칙 3)."""
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / f"{kind}-{now.astimezone(KST):%Y-%m}.jsonl"
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path
