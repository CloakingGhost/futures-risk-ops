"""실행기가 직접 읽는 지금 값(가짜 kubectl, 합성값). 읽지 못하면 None."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from actions_support import deployment

from ops_agent import kube
from ops_agent.actions import facts

NOW = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)  # 월 10:00 KST
END = int(NOW.timestamp())


def _matrix(points: list[tuple[int, float]]) -> bytes:
    values = [[ts, str(value)] for ts, value in points]
    return json.dumps({"status": "success", "data": {"result": [{"metric": {}, "values": values}]}}).encode()


class Cluster:
    def __init__(self, series: dict[str, list[tuple[int, float]]], alerts: list[dict] | None = None,
                 fail: set[str] | None = None) -> None:
        self.series, self.alerts, self.fail = series, alerts or [], fail or set()
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], timeout: float) -> tuple[int, bytes, bytes]:
        self.calls.append(argv)
        assert "--as=system:serviceaccount:margin-watch:ops-agent-reader" in argv  # 읽기 계정만
        last = argv[-1]
        if last.startswith(kube.PROMETHEUS_QUERY_RANGE):
            expr = parse_qs(urlsplit(last).query)["query"][0]
            if expr in self.fail:
                return 1, b"", b"boom"
            return 0, _matrix(self.series.get(expr, [])), b""
        if last == kube.ALERTMANAGER_ALERTS:
            return 0, json.dumps(self.alerts).encode(), b""
        if "deployments" in argv and argv[argv.index("deployments") + 1] in ("collector", "risk"):
            return 0, deployment(), b""
        if "pods" in argv:
            pod = {"metadata": {"labels": {"app.kubernetes.io/name": "collector"}},
                   "status": {"phase": "Running", "startTime": "2026-12-13T16:00:00Z"}}
            return 0, json.dumps({"items": [pod]}).encode(), b""
        return 1, b"", b"unexpected"


def test_read_facts_combines_metrics_pods_and_alerts():
    cluster = Cluster(
        {
            facts.Q_SESSION: [(END - 30, 1.0), (END, 1.0)],
            facts.Q_AUCTION: [(END, 0.0)],
            facts.Q_SUBSCRIBED: [(END - 600, 1.0), (END - 360, 1.0), (END - 330, 0.0), (END, 0.0)],
            facts.Q_LAST_TRADE: [(END, float(END - 700))],
        },
        alerts=[{"labels": {"alertname": "PodRestartingRepeatedly", "container": "collector"},
                 "status": {"state": "active"}, "fingerprint": "f1", "startsAt": "2026-12-14T00:50:00Z"}],
    )
    got = facts.read_facts(NOW, runner=cluster)
    assert got.session_open is True and got.closing_auction is False
    assert got.not_subscribed_seconds == 360  # 마지막 SUBSCRIBED 가 6분 전
    assert got.last_trade_age_seconds == 700
    assert got.collector_replicas == 1 and got.risk_ready is True
    assert got.collector_restart_alert is True
    assert got.collector_started_at == datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)


def test_unreadable_values_become_none():
    cluster = Cluster({}, fail={facts.Q_SESSION})
    got = facts.read_facts(NOW, runner=cluster)
    assert got.session_open is None
    assert got.not_subscribed_seconds is None  # 시리즈 없음 = 모름
    assert got.last_trade_age_seconds is None


def test_rollout_done_rules():
    assert facts.rollout_done(json.loads(deployment()))
    assert not facts.rollout_done(json.loads(deployment(done=False)))
    assert facts.rollout_done(json.loads(deployment(replicas=0)))
