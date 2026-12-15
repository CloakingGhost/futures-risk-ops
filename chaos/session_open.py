"""장 열림 판정(U6 chaos/ 의 안전장치). 실데이터 세션 캘린더(config/session-calendar.yaml)를 읽어 지금 장이 열려 있거나
곧(--lead-minutes 안에) 열리면 종료 코드 3, 닫혀 있으면 0. 파일을 못 읽으면 4(그때도 주입하지 않는다).

규칙은 collector SessionCalendar 와 같다: 평일이면서 휴장일이 아니거나 덮어쓰기가 세션 하나를 연 날이 거래일, 주간장은 그날,
야간장은 그날 저녁에 열어 다음 날 닫는다. 덮어쓰기는 세션 시각을 바꾸거나 닫는다. 휴장일이 덮어쓰기보다 앞선다.

    python chaos/session_open.py [--calendar FILE] [--now 2026-12-15T16:30:00] [--lead-minutes 20]
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import yaml

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent


def _hours(v: object) -> tuple[time, time] | None:
    if v == "closed":
        return None
    assert isinstance(v, dict)
    return time.fromisoformat(str(v["open"])), time.fromisoformat(str(v["close"]))


class Calendar:
    def __init__(self, doc: dict) -> None:
        reg = doc["regular"]
        self.regular = {"day": _hours(reg["day"]), "night": _hours(reg["night"])}
        self.holidays = {date.fromisoformat(str(h["date"])) for h in doc.get("holidays") or []}
        self.overrides: dict[date, dict[str, tuple[time, time] | None]] = {}
        for o in doc.get("overrides") or []:
            d = date.fromisoformat(str(o["date"]))
            self.overrides[d] = {s: _hours(o[s]) for s in ("day", "night") if s in o}

    def trading_day(self, d: date) -> bool:
        if d in self.holidays:
            return False
        if d.weekday() < 5:
            return True
        return any(h is not None for h in self.overrides.get(d, {}).values())

    def windows(self, d: date) -> list[tuple[str, datetime, datetime]]:
        if not self.trading_day(d):
            return []
        out = []
        for s in ("day", "night"):
            o_d = self.overrides.get(d, {})
            h = o_d[s] if s in o_d else self.regular[s]
            if h is None:
                continue
            o, c = h
            start = datetime.combine(d, o, KST)
            end = datetime.combine(d + timedelta(days=1) if c <= o else d, c, KST)
            out.append((s, start, end))
        return out

    def open_at(self, now: datetime, lead: timedelta) -> str | None:
        """now 에 열려 있거나 lead 안에 열리는 세션 이름. 없으면 None."""
        for d in (now.date() - timedelta(days=1), now.date(), now.date() + timedelta(days=1)):
            for s, start, end in self.windows(d):
                if start - lead <= now < end:
                    return s
        return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--calendar", type=Path, default=ROOT / "config" / "session-calendar.yaml")
    p.add_argument("--now", help="KST time for tests, e.g. 2026-12-15T16:30:00")
    p.add_argument("--lead-minutes", type=int, default=20)
    a = p.parse_args(argv)
    try:
        cal = Calendar(yaml.safe_load(a.calendar.read_text(encoding="utf-8")))
    except Exception as e:  # noqa: BLE001 - 어떤 오류든 '주입 안 함'
        print(f"cannot read session calendar: {type(e).__name__}", file=sys.stderr)
        return 4
    now = datetime.fromisoformat(a.now).replace(tzinfo=KST) if a.now else datetime.now(KST)
    s = cal.open_at(now, timedelta(minutes=a.lead_minutes))
    if s:
        print(f"market open or opening within {a.lead_minutes} min ({s} session) at {now:%Y-%m-%d %H:%M} KST")
        return 3
    print(f"market closed at {now:%Y-%m-%d %H:%M} KST")
    return 0


if __name__ == "__main__":
    sys.exit(main())
