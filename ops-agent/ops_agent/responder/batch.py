"""새로 본 알람을 할 일로 나눈다: 늦은 것, 묶음(조사), 대기 초과.

- 처음 본 때가 시작 뒤 late_minutes 를 넘었으면(절전에서 깨어남 등) 조사하지 않고 '늦어서 생략'.
- 시작 시각이 batch_seconds 안에 모인 알람은 한 조사로 묶는다(가장 이른 시작 기준). 묶으려고 따로 기다리지는 않는다:
  첫 보고 2분 목표 때문이다. 조사 중에 새로 울린 알람은 다음 폴링에서 새 묶음이 된다.
- 조사는 한 번에 하나(동시 1). 같은 폴링에서 나온 묶음은 하나가 돌고 queue_max 개가 기다린다. 나머지는 '대기 초과'.
상한(시간당·하루)은 조사 직전에 본다(앞 조사가 끝나야 수가 정해지므로).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from ops_agent.responder.poll import Alert

Kind = Literal["investigate", "late", "queue"]


@dataclass(frozen=True)
class Plan:
    kind: Kind
    alerts: tuple[Alert, ...]


def group(alerts: list[Alert], batch_seconds: int) -> list[tuple[Alert, ...]]:
    groups: list[list[Alert]] = []
    for alert in sorted(alerts, key=lambda a: (a.starts_at, a.name)):
        if groups and alert.starts_at - groups[-1][0].starts_at <= timedelta(seconds=batch_seconds):
            groups[-1].append(alert)
        else:
            groups.append([alert])
    return [tuple(g) for g in groups]


def plan(new: list[Alert], now: datetime, *, batch_seconds: int, late_minutes: int, queue_max: int) -> list[Plan]:
    late = tuple(a for a in new if now - a.starts_at > timedelta(minutes=late_minutes))
    fresh = [a for a in new if a not in late]
    plans: list[Plan] = [Plan("late", late)] if late else []
    groups = group(fresh, batch_seconds)
    keep = 1 + queue_max
    plans += [Plan("investigate", g) for g in groups[:keep]]
    overflow = tuple(a for g in groups[keep:] for a in g)
    if overflow:
        plans.append(Plan("queue", overflow))
    return plans
