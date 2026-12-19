"""가드와 승인 메시지가 쓰는 '지금 값'. 모델이 아니라 실행기가 읽기 계정(--as ops-agent-reader)으로 직접 읽는다.

읽지 못한 값은 None 이다. 가드는 None 을 '모름'으로 보고 collector 조치를 거절한다(닫힌 쪽으로 실패).
PromQL 은 여기의 고정 문자열이고, kube.py 의 허용 경로(Prometheus query_range, Alertmanager 알람 목록,
요청한 구역의 get -o json)만 쓴다. 지표·파드·알람은 요청의 구역(실데이터 | 연습 구역) 것만 본다.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

from ops_agent import kube
from ops_agent.responder import poll

log = logging.getLogger("ops_agent.actions")

WINDOW_SECONDS = 600  # 최근 10분을 본다
STEP_SECONDS = 30

# 네임스페이스를 꼭 적는다: 연습 구역이 떠 있으면 같은 이름의 지표가 둘이 된다. 연습 구역은 이 글자만 바꿔 묻는다(rules.sh 와 같은 방식)
_REAL = f'namespace="{kube.NAMESPACE}"'
Q_SESSION = f"max(collector_market_session_open{{{_REAL}}})"
Q_AUCTION = f"max(collector_closing_auction{{{_REAL}}})"
Q_SUBSCRIBED = f'max(collector_ws_state{{{_REAL}, state="SUBSCRIBED"}})'
Q_LAST_TRADE = f"max(collector_last_trade_received_timestamp_seconds{{{_REAL}}})"


@dataclass(frozen=True)
class Facts:
    read_at: datetime
    session_open: bool | None = None
    closing_auction: bool | None = None
    # SUBSCRIBED 가 아닌 채로 지난 초(지금 SUBSCRIBED 면 0, 최근 10분 내내 아니면 600 이상)
    not_subscribed_seconds: float | None = None
    # 마지막 체결 수신 뒤 지난 초(아직 한 번도 없으면 None)
    last_trade_age_seconds: float | None = None
    collector_replicas: int | None = None
    collector_started_at: datetime | None = None  # 지금 collector 파드의 시작 시각(UTC)
    collector_restart_alert: bool | None = None  # PodRestartingRepeatedly 가 collector 로 지금 울리는가
    risk_ready: bool | None = None


def _series(expr: str, now: datetime, runner: kube.Runner | None) -> list[tuple[int, float]]:
    end = int(now.timestamp())
    query = urlencode({"query": expr, "start": end - WINDOW_SECONDS, "end": end, "step": STEP_SECONDS})
    body = kube.run_kubectl(["get", "--raw", f"{kube.PROMETHEUS_QUERY_RANGE}?{query}"], runner=runner)
    payload = json.loads(body)
    if payload.get("status") != "success":
        raise kube.KubectlError("prometheus rejected the query")
    result = payload["data"]["result"]
    if not result:
        return []
    return sorted((int(float(ts)), float(value)) for ts, value in result[0]["values"])


def _last(points: list[tuple[int, float]]) -> float | None:
    return points[-1][1] if points else None


def _guard(name: str, read: Callable[[], Any]) -> Any:
    try:
        return read()
    except (kube.KubectlError, poll.PollError, ValueError, KeyError, TypeError, IndexError) as error:
        log.warning("fact unavailable: %s (%s)", name, type(error).__name__)
        return None


def _not_subscribed(points: list[tuple[int, float]], now: datetime) -> float | None:
    if not points:
        return None
    last_on = max((ts for ts, value in points if value >= 1), default=None)
    if last_on is not None and points[-1][1] >= 1:
        return 0.0
    since = last_on if last_on is not None else points[0][0]
    return max(0.0, now.timestamp() - since)


def _collector_pod_start(body: str) -> datetime | None:
    items = json.loads(body).get("items", [])
    starts = [
        item["status"]["startTime"]
        for item in items
        if (item.get("metadata", {}).get("labels", {}).get("app.kubernetes.io/name") == "collector")
        and item.get("status", {}).get("phase") == "Running"
        and item.get("status", {}).get("startTime")
    ]
    if not starts:
        return None
    return max(datetime.fromisoformat(text.replace("Z", "+00:00")) for text in starts).astimezone(timezone.utc)


def _deployment(body: str) -> dict[str, Any]:
    return json.loads(body)


def rollout_done(deployment: dict[str, Any]) -> bool:
    """rollout 이 끝났나: 새 세대를 컨트롤러가 봤고, 바라는 수만큼 새 파드가 준비됐다(0 이면 남은 파드 없음)."""
    meta, spec, status = deployment.get("metadata", {}), deployment.get("spec", {}), deployment.get("status", {})
    want = spec.get("replicas", 1)
    if status.get("observedGeneration", 0) < meta.get("generation", 0):
        return False
    if want == 0:
        return status.get("replicas", 0) == 0
    return (
        status.get("updatedReplicas", 0) == want
        and status.get("availableReplicas", 0) == want
        and status.get("replicas", 0) == want
    )


def _get(what: list[str], env: str, runner: kube.Runner | None) -> str:
    namespace = kube.OPERATOR_ENVS[env][0]
    return kube.run_kubectl(["get", *what, "-n", namespace, "-o", "json"], runner=runner, namespace=namespace)


def read_deployment(name: str, runner: kube.Runner | None = None, *, env: str = "real") -> dict[str, Any]:
    return _deployment(_get(["deployments", name], env, runner))


def read_facts(now: datetime, env: str = "real", runner: kube.Runner | None = None) -> Facts:
    def series(expr: str) -> list[tuple[int, float]]:
        return _series(expr.replace(_REAL, f'namespace="{kube.OPERATOR_ENVS[env][0]}"'), now, runner)

    restart_alert = "PodRestartingRepeatedly" if env == "real" else "ReplayPodRestartingRepeatedly"
    session = _guard("session", lambda: _last(series(Q_SESSION)))
    auction = _guard("closing_auction", lambda: _last(series(Q_AUCTION)))
    subscribed = _guard("subscribed", lambda: _not_subscribed(series(Q_SUBSCRIBED), now))
    last_trade = _guard("last_trade", lambda: _last(series(Q_LAST_TRADE)))
    collector = _guard("collector", lambda: read_deployment("collector", runner, env=env))
    risk = _guard("risk", lambda: read_deployment("risk", runner, env=env))
    started = _guard(
        "collector_pod",
        lambda: _collector_pod_start(_get(["pods"], env, runner)),
    )
    alerts = _guard(
        "alerts",
        lambda: poll.parse_alerts(kube.run_kubectl(["get", "--raw", kube.ALERTMANAGER_ALERTS], runner=runner),
                                  [restart_alert]),
    )
    return Facts(
        read_at=now,
        session_open=None if session is None else session >= 1,
        closing_auction=None if auction is None else auction >= 1,
        not_subscribed_seconds=subscribed,
        last_trade_age_seconds=(now.timestamp() - last_trade) if last_trade else None,
        collector_replicas=None if collector is None else int(collector.get("spec", {}).get("replicas", 1)),
        collector_started_at=started,
        collector_restart_alert=None
        if alerts is None
        else any(alert.labels.get("container") == "collector" for alert in alerts),
        risk_ready=None if risk is None else rollout_done(risk),
    )
