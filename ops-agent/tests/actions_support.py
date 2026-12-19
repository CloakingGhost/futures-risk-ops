"""실행기 시험 도구. 값은 모두 손으로 만든 합성값이다(실제 클러스터·Slack 값이 아니다)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ops_agent.actions import config as config_mod
from ops_agent.actions.audit import AuditLog
from ops_agent.actions.executor import Executor
from ops_agent.actions.facts import Facts
from ops_agent.actions.service import Approver, Daemon, SlackIdentity
from ops_agent.common import KST

# 합성 시각: 2026-12-12(토) 11:00 KST. 장이 닫힌 주말
START = datetime(2026, 12, 12, 2, 0, 0, tzinfo=timezone.utc)
SLACK = SlackIdentity(member_id="UFAKE00001", channel="CFAKE00001", bot_id="BFAKE00001")
CLI_USER = "fake-user"


class Clock:
    def __init__(self, start: datetime = START) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class Kubectl:
    """가짜 kubectl. 부른 명령을 모으고, 정해 둔 결과를 돌려준다."""

    def __init__(self, code: int = 0, out: bytes = b"ok", err: bytes = b"") -> None:
        self.calls: list[list[str]] = []
        self.result = (code, out, err)

    def __call__(self, argv: list[str], timeout: float) -> tuple[int, bytes, bytes]:
        self.calls.append(argv)
        return self.result


def deployment(replicas: int = 1, done: bool = True) -> bytes:
    status: dict[str, Any] = {"observedGeneration": 4 if done else 3}
    if replicas:
        status.update(replicas=replicas, updatedReplicas=replicas if done else 0, availableReplicas=replicas)
    return json.dumps({"metadata": {"generation": 4}, "spec": {"replicas": replicas}, "status": status}).encode()


def closed_market(now: datetime, **changes: Any) -> Facts:
    base = Facts(
        read_at=now,
        session_open=False,
        closing_auction=False,
        not_subscribed_seconds=0.0,
        last_trade_age_seconds=3600.0,
        collector_replicas=1,
        collector_started_at=now - timedelta(hours=7),
        collector_restart_alert=False,
        risk_ready=True,
    )
    return replace(base, **changes)


def config(**changes: Any) -> config_mod.Config:
    return replace(config_mod.load(), **changes)


class World:
    """실행기 한 벌: 저장소(tmp), 감사 로그, 가짜 시계·지표·kubectl."""

    def __init__(self, tmp: Path, cfg: config_mod.Config | None = None, facts: Facts | None = None) -> None:
        from ops_agent.actions.store import Store

        self.clock = Clock()
        self.cfg = cfg or config(collector_actions_enabled=True)
        self.store = Store(tmp / "actions")
        self.audit = AuditLog(self.store.audit_dir, self.clock)
        self.facts_value = facts
        self.facts_envs: list[str] = []
        self.write = Kubectl()
        self.read = Kubectl(out=deployment())
        self.posted: list[str] = []
        self.updates: list[tuple[str, str]] = []
        self.notices: list[str] = []
        self.executor = Executor(
            self.cfg, self.store, self.audit, clock=self.clock, facts=self.facts,
            write_runner=self.write, read_runner=self.read,
        )
        self.daemon = Daemon(
            self.cfg, self.store, self.audit, self.executor, self, clock=self.clock, facts=self.facts,
            slack=SLACK, cli_user=CLI_USER,
        )

    def facts(self, now: datetime, env: str = "real") -> Facts:
        self.facts_envs.append(env)
        return self.facts_value if self.facts_value is not None else closed_market(now)

    # Notifier
    def post_request(self, request, facts, note):  # noqa: ANN001, ANN201
        self.posted.append(request.id)
        return {"channel": SLACK.channel, "ts": f"1765500000.{len(self.posted):06d}"}

    def update_request(self, request, message, text):  # noqa: ANN001, ANN201
        self.updates.append((request.id, text))

    def notice(self, text):  # noqa: ANN001, ANN201
        self.notices.append(text)

    # 도우미
    def propose(self, action: str = "restart", target: str = "risk", *, drill: bool = False, origin: str = "cli:x",
                alerts: list[str] | None = None, env: str = "real"):  # noqa: ANN201
        proposal = {"action": action, "target": target, "why": "합성 이유", "drill": drill, "alerts": alerts or []}
        return self.daemon.propose(proposal, origin, env)

    def slack_click(self, request_id: str, **changes: str) -> Approver:
        stored = self.store.load(request_id)
        message = stored[1] if stored else {"channel": "", "ts": ""}
        values = {"user": SLACK.member_id, "channel": SLACK.channel, "bot_id": SLACK.bot_id,
                  "message_ts": (message or {}).get("ts", "")}
        values.update(changes)
        return Approver("slack", **values)

    def cli(self) -> Approver:
        return Approver("cli", CLI_USER)

    def events(self, request_id: str | None = None) -> list[str]:
        return [item["event"] for item in self.audit.lines()
                if request_id is None or item.get("request_id") == request_id]


def kst(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=KST)
