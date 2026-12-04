"""Alertmanager 의 울리는 알람 목록 읽기. kubectl 은 kube.py 를 거치고(읽기 계정 --as), 경로와 쿼리는 고정이다."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ops_agent import kube

# 알람 라벨·주석에서 프롬프트·Slack 으로 넘길 길이 상한
MAX_TEXT = 300


class PollError(RuntimeError):
    """알람 목록을 읽지 못했거나 응답 모양이 다르다."""


@dataclass(frozen=True)
class Alert:
    name: str
    fingerprint: str
    starts_at: datetime  # UTC
    severity: str = ""
    labels: dict[str, str] = field(default_factory=dict, compare=False)
    summary: str = ""
    description: str = ""

    @property
    def key(self) -> str:
        """같은 발생: fingerprint + 시작 시각. Alertmanager 가 같은 알람을 다시 알려도 이 값은 같다."""
        return f"{self.fingerprint}@{self.starts_at.isoformat()}"

    @property
    def drill(self) -> bool:
        """drill-alerts.sh 가 넣은 시험 알람(job=drill)."""
        return self.labels.get("job") == "drill"


_FRACTION = re.compile(r"(\.\d{6})\d+")


def parse_time(text: str) -> datetime:
    """Alertmanager 시각(RFC 3339, 나노초까지, Z). Python 은 소수 6자리까지 읽는다."""
    try:
        parsed = datetime.fromisoformat(_FRACTION.sub(r"\1", text.replace("Z", "+00:00")))
    except (AttributeError, ValueError):
        raise PollError("alert has an unreadable startsAt") from None
    if parsed.tzinfo is None:
        raise PollError("alert startsAt has no time zone")
    return parsed.astimezone(timezone.utc)


def _text(value: object) -> str:
    return value[:MAX_TEXT] if isinstance(value, str) else ""


def parse_alerts(body: str, targets: Iterable[str]) -> list[Alert]:
    """/api/v2/alerts 응답에서 대상 알람만 골라 시작 시각 순으로. Watchdog 같은 스택 기본 알람은 버린다."""
    wanted = set(targets)
    try:
        items = json.loads(body)
    except json.JSONDecodeError:
        raise PollError("alertmanager answer is not JSON") from None
    if not isinstance(items, list):
        raise PollError("alertmanager answer is not a list")
    alerts = []
    for item in items:
        if not isinstance(item, dict):
            continue
        labels = item.get("labels") if isinstance(item.get("labels"), dict) else {}
        name = labels.get("alertname")
        state = (item.get("status") or {}).get("state") if isinstance(item.get("status"), dict) else None
        if name not in wanted or state != "active" or not isinstance(item.get("fingerprint"), str):
            continue
        annotations = item.get("annotations") if isinstance(item.get("annotations"), dict) else {}
        try:
            starts_at = parse_time(item.get("startsAt"))
        except PollError:
            continue  # 한 건이 이상해도 나머지 알람은 조사한다
        alerts.append(
            Alert(
                name=name,
                fingerprint=item["fingerprint"][:64],
                starts_at=starts_at,
                severity=_text(labels.get("severity")),
                labels={str(k)[:60]: _text(v) for k, v in labels.items()},
                summary=_text(annotations.get("summary")),
                description=_text(annotations.get("description")),
            )
        )
    return sorted(alerts, key=lambda alert: (alert.starts_at, alert.name))


def fetch(targets: Iterable[str], *, runner: kube.Runner | None = None) -> list[Alert]:
    try:
        body = kube.run_kubectl(["get", "--raw", kube.ALERTMANAGER_ALERTS], runner=runner)
    except kube.KubectlError as error:
        raise PollError(str(error)) from None
    return parse_alerts(body, targets)
