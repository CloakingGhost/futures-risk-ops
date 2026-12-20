"""실행기. 쓰기 kubectl(kube.run_kubectl_operator)을 부르는 유일한 모듈이다(tests/test_actions_boundary.py).

execute(grant) 순서(U5 계획 5-7):
  1. Grant 인지 → 2. 감사 로그를 파일에서 다시 읽고 체인 확인 → 3. 그 요청의 approved 줄이 Grant 와 같은지
  → 4. 저장된 요청이 승인 때와 같은지(해시) → 5. 이미 실행했는지 → 6. 긴급 중단 → 7. 만료 → 8. 가드
  → 'executing' 줄을 먼저 쓰고 → kubectl → 결과 줄 → (진짜 실행이면) 사후 확인.
어느 단계든 걸리면 'denied' 줄을 쓰고 kubectl 을 부르지 않는다.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ops_agent import kube
from ops_agent.actions import guards
from ops_agent.actions.approvals import Grant
from ops_agent.actions.audit import AuditError, AuditLog
from ops_agent.actions.config import Config
from ops_agent.actions.facts import Facts, read_deployment, rollout_done
from ops_agent.actions.model import FINAL, utc_text
from ops_agent.actions.store import Store, state_of
from ops_agent.redact import redact

log = logging.getLogger("ops_agent.actions")
ACTOR = "executor"
VERIFY_POLL_SECONDS = 5


@dataclass(frozen=True)
class Outcome:
    status: str  # executed_dry_run | verified | verify_timeout | failed | denied
    reason: str = ""
    line: dict[str, Any] | None = None  # 마지막으로 쓴 감사 줄(Slack 고정점)


class Executor:
    def __init__(
        self,
        cfg: Config,
        store: Store,
        audit: AuditLog,
        *,
        clock: Callable[[], datetime],
        facts: Callable[[datetime, str], Facts],  # (지금, 구역)
        write_runner: kube.Runner | None = None,
        read_runner: kube.Runner | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.cfg, self.store, self.audit = cfg, store, audit
        self.clock, self.facts = clock, facts
        self.write_runner, self.read_runner = write_runner, read_runner
        self.sleep = sleep or (lambda seconds: None)

    def _deny(self, request_id: str | None, reason: str, **detail: Any) -> Outcome:
        log.warning("execution denied: request=%s reason=%s", request_id, reason)
        line = self.audit.append("denied", actor=ACTOR, request_id=request_id, reason=reason, **detail)
        return Outcome("denied", reason, line)

    def execute(self, grant: Grant) -> Outcome:
        if not isinstance(grant, Grant):
            # Grant 가 아니면 요청 ID 도 믿지 않는다
            return self._deny(None, "no_grant")
        request = grant.request
        try:
            lines = self.audit.lines()
        except (AuditError, OSError):
            return self._deny(request.id, "audit_unreadable")
        approval = next((item for item in lines if item.get("seq") == grant.approval_seq), None)
        if (
            approval is None
            or approval.get("hash") != grant.approval_hash
            or approval.get("event") != "approved"
            or approval.get("request_id") != request.id
            or (approval.get("detail") or {}).get("request_hash") != request.hash
        ):
            return self._deny(request.id, "approval_not_in_audit")
        stored = self.store.load(request.id)
        if stored is None or stored[0].hash != request.hash:
            return self._deny(request.id, "hash_mismatch")
        after = [item for item in lines if item.get("request_id") == request.id and item["seq"] > grant.approval_seq]
        if any(item.get("event") == "executing" or item.get("event") in FINAL for item in after):
            return self._deny(request.id, "already_used")
        if state_of(lines, request.id) != "approved":
            return self._deny(request.id, "already_used")
        if self.store.kill_engaged():
            return self._deny(request.id, "kill_switch")
        now = self.clock()
        if request.expired(now):
            return self._deny(request.id, "expired")
        facts = self.facts(now, request.env)
        reason = guards.check(request, now, facts, lines, self.cfg)
        if reason:
            return self._deny(request.id, reason)

        dry_run = request.drill
        common = {
            "action": request.action,
            "target": request.target,
            "dry_run": dry_run,
            "env": request.env,
            "request_hash": request.hash,
            "expires_at": request.expires_at,
            "approval_seq": grant.approval_seq,
        }
        self.audit.append("executing", actor=ACTOR, request_id=request.id, **common)
        try:
            kube.run_kubectl_operator(
                request.action,
                request.target,
                request.id,
                restarted_at=utc_text(now),
                dry_run=dry_run,
                env=request.env,
                runner=self.write_runner,
            )
        except kube.KubectlError as error:
            message = redact(str(error))[:300]
            log.error("execution failed: request=%s %s", request.id, message)
            line = self.audit.append("failed", actor=ACTOR, request_id=request.id, error=message)
            return Outcome("failed", message, line)
        if dry_run:
            line = self.audit.append("executed_dry_run", actor=ACTOR, request_id=request.id)
            return Outcome("executed_dry_run", line=line)
        self.audit.append("executed", actor=ACTOR, request_id=request.id)
        return self._verify(request.id, request.target, request.env)

    def _verify(self, request_id: str, target: str, env: str) -> Outcome:
        """읽기 계정으로 rollout 이 끝났는지 본다. collector 를 세션 중에 띄웠으면 구독까지."""
        started = self.clock()
        while True:
            done = False
            try:
                done = rollout_done(read_deployment(target, self.read_runner, env=env))
                if done and target == "collector":
                    facts = self.facts(self.clock(), env)
                    if facts.session_open and facts.collector_replicas != 0:
                        done = facts.not_subscribed_seconds == 0
            except (kube.KubectlError, ValueError, KeyError):
                done = False
            elapsed = (self.clock() - started).total_seconds()
            if done:
                line = self.audit.append("verified", actor=ACTOR, request_id=request_id, seconds=round(elapsed, 1))
                return Outcome("verified", line=line)
            if elapsed >= self.cfg.verify_seconds:
                line = self.audit.append("verify_timeout", actor=ACTOR, request_id=request_id, seconds=round(elapsed))
                return Outcome("verify_timeout", line=line)
            self.sleep(VERIFY_POLL_SECONDS)
