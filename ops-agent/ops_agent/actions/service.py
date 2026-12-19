"""실행기 본체(Daemon). 상태와 감사 로그를 바꾸는 것은 이 객체의 메서드뿐이고, 한 스레드에서만 부른다.

받는 것: 응답기·CLI 의 inbox 파일(제안·승인·거부·중단·재개), Slack 버튼(PR-B, 큐로 들어옴), 만료 청소.
알림(Slack 게시·고치기)은 Notifier 로 한다. Slack 이 없을 때는 LogNotifier(기록만).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from ops_agent.actions import guards
from ops_agent.actions.approvals import GrantError, grant
from ops_agent.actions.audit import AuditLog
from ops_agent.actions.config import Config
from ops_agent.actions.executor import Executor, Outcome
from ops_agent.actions.facts import Facts
from ops_agent.actions.model import PENDING, REQUEST_ID, ProposalError, Request, build_request
from ops_agent.actions.store import Store, is_final, state_of

log = logging.getLogger("ops_agent.actions")


@dataclass(frozen=True)
class Approver:
    """누가 눌렀나. kind 는 'slack' 또는 'cli'. Slack 이면 채널·메시지(ts)·그 메시지를 올린 봇까지 온다."""

    kind: str
    user: str
    channel: str = ""
    bot_id: str = ""  # 클릭한 메시지를 올린 봇
    message_ts: str = ""

    @property
    def actor(self) -> str:
        return f"{self.kind}:{self.user}"


@dataclass(frozen=True)
class SlackIdentity:
    """승인을 인정할 Slack 값. 멤버·채널은 환경변수, 봇 ID 는 시작할 때 auth.test 가 알려 준 값.

    [계획 V2] 처음 계획의 '앱 ID' 대신 봇 ID 를 본다. auth.test 는 앱 ID 를 주지 않고(권한을 더 줘야 함),
    Socket Mode 연결 자체가 우리 앱 토큰으로만 열리므로 앱 ID 확인이 더 지켜 주는 것이 없다.
    """

    member_id: str
    channel: str
    bot_id: str


class Notifier(Protocol):
    def post_request(self, request: Request, facts: Facts, guard_note: str) -> dict[str, str] | None: ...
    def update_request(self, request: Request, message: dict[str, str] | None, text: str) -> None: ...
    def notice(self, text: str) -> None: ...


class LogNotifier:
    """Slack 없이(PR-A, 또는 Slack 이 꺼졌을 때). 기록만 한다."""

    def post_request(self, request: Request, facts: Facts, guard_note: str) -> dict[str, str] | None:
        log.info("request %s: %s %s (expires %s) %s", request.id, request.action, request.target, request.expires_at,
                 guard_note)
        return None

    def update_request(self, request: Request, message: dict[str, str] | None, text: str) -> None:
        # text 는 Slack 에 쓰는 한국어 문구다. 로그는 영어만(Windows 콘솔 인코딩) — 결과는 Daemon 이 따로 남긴다
        log.info("request %s: message update skipped (slack disabled)", request.id)

    def notice(self, text: str) -> None:
        log.info("notice: %s", text)


RESULT_KO = {
    "verified": "실행됨, 확인됨",
    "verify_timeout": "실행됨, 확인 시간 초과(런북으로 확인)",
    "executed_dry_run": "시험: 서버 dry-run 으로만 실행됨(클러스터 변경 없음)",
    "failed": "실행 실패",
    "denied": "거절됨",
}


REPLAY_NOTE = "연습 구역(margin-watch-replay, 합성 데이터)에만 실행된다. 실제 수집기는 바뀌지 않는다"


class Daemon:
    def __init__(
        self,
        cfg: Config,
        store: Store,
        audit: AuditLog,
        executor: Executor,
        notifier: Notifier,
        *,
        clock: Callable[[], datetime],
        facts: Callable[[datetime, str], Facts],  # (지금, 구역)
        slack: SlackIdentity | None = None,
        cli_user: str = "",
    ) -> None:
        self.cfg, self.store, self.audit, self.executor = cfg, store, audit, executor
        self.notifier, self.clock, self.facts = notifier, clock, facts
        self.slack, self.cli_user = slack, cli_user

    # ---- 제안 → 요청 ----
    def propose(self, proposal: dict[str, Any], origin: str, env: str = "real") -> Request | None:
        now = self.clock()
        request_id = proposal.get("request_id")
        if request_id is not None and (not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id)):
            request_id = None
        summary = {"action": proposal.get("action"), "target": proposal.get("target"), "alerts": proposal.get("alerts"),
                   "env": env}
        self.audit.append("proposal_received", actor=origin, request_id=request_id, **summary)
        if self.store.kill_engaged():
            self.audit.append("proposal_dropped", actor="executor", request_id=request_id, reason="kill_switch")
            return None
        if request_id and self.store.load(request_id) is not None:
            self.audit.append("proposal_dropped", actor="executor", request_id=request_id, reason="duplicate_id")
            return None
        try:
            request = build_request(
                proposal, origin=origin, now=now, expiry_seconds=self.cfg.expiry_seconds, request_id=request_id,
                env=env,
            )
        except ProposalError as error:
            self.audit.append("proposal_dropped", actor="executor", request_id=request_id, reason=str(error)[:200])
            return None
        self.store.save(request)
        self.audit.append("requested", actor=origin, request_id=request.id, request=request.to_dict(),
                          request_hash=request.hash)
        facts = self.facts(now, request.env)
        if request.env == "replay":
            note = REPLAY_NOTE
        else:
            note = guards.token_hint(facts, now) if request.target == "collector" else ""
        message = self.notifier.post_request(request, facts, note)
        if message is not None:
            self.store.save(request, message)
            self.audit.append("posted", actor="executor", request_id=request.id, channel=message.get("channel", ""),
                              ts=message.get("ts", ""))
        return request

    # ---- 승인·거부 ----
    def _authorized(self, who: Approver, message: dict[str, str] | None) -> str | None:
        """None 이면 인정. 아니면 거절 이유."""
        if who.kind == "cli":
            return None if who.user and who.user == self.cli_user else "not_approver"
        if who.kind != "slack" or self.slack is None:
            return "not_approver"
        if who.user != self.slack.member_id:
            return "not_approver"
        if who.channel != self.slack.channel:
            return "wrong_channel"
        if who.bot_id != self.slack.bot_id:
            return "wrong_message"
        # 클릭 출처: 실행기가 이 요청을 올린 그 메시지의 버튼만(가짜 메시지 차단, U5 계획 16절)
        if message is None or who.message_ts != message.get("ts") or who.channel != message.get("channel"):
            return "wrong_message"
        return None

    def _pending(self, request_id: str) -> tuple[Request, dict[str, str] | None] | str:
        stored = self.store.load(request_id) if isinstance(request_id, str) else None
        if stored is None:
            return "unknown_request"
        state = state_of(self.audit.lines(), request_id)
        if state not in PENDING:
            return "already_used" if is_final(state) or state == "approved" else "not_pending"
        return stored

    def approve(self, request_id: str, who: Approver) -> Outcome:
        found = self._pending(request_id)
        if isinstance(found, str):
            if found in ("already_used", "not_pending"):
                # 이미 끝났거나 진행 중인 요청에 늦게 온 클릭(여러 번 누름 등). 상태를 바꾸지 않는 사건으로만 남긴다.
                # 'denied' 로 쓰면 끝 상태(executed_dry_run 등)를 덮어쓴다(2026-12-14 U5 S7 에서 확인: 3번 눌러 state=denied)
                line = self.audit.append("approval_refused", actor=who.actor, request_id=request_id, reason=found)
                return Outcome("denied", found, line)
            # 모르는 요청 ID 는 감사 줄에 그대로 쓰지 않는다(모양이 맞을 때만)
            rid = request_id if isinstance(request_id, str) and REQUEST_ID.fullmatch(request_id) else None
            line = self.audit.append("denied", actor=who.actor, request_id=rid, reason=found)
            return Outcome("denied", found, line)
        request, message = found
        reason = self._authorized(who, message)
        if reason:
            line = self.audit.append("approval_refused", actor=who.actor, request_id=request.id, reason=reason)
            return Outcome("denied", reason, line)
        reason = None
        if self.store.kill_engaged():
            reason = "kill_switch"
        elif request.expired(self.clock()):
            reason = "expired"
        if reason:
            line = self.audit.append("denied", actor=who.actor, request_id=request.id, reason=reason)
            if reason in ("expired", "kill_switch"):
                self.notifier.update_request(request, message, f"거절됨({reason}) · 감사 {AuditLog.anchor(line)}")
            return Outcome("denied", reason, line)
        approved = self.audit.append("approved", actor=who.actor, request_id=request.id, request_hash=request.hash)
        # 실행 직전 확인·실행·사후 확인에 몇 초~십몇 초가 걸린다. 그동안 버튼이 남아 있으면 다시 누르게 되므로
        # 먼저 버튼을 닫고 '승인됨, 실행 중'으로 바꾼다(2026-12-14 S7: 첫 클릭부터 결과까지 12초, 그 사이 2번 더 누름)
        self.notifier.update_request(request, message, f"승인됨 · 실행 직전 확인과 실행 중 · 감사 {AuditLog.anchor(approved)}")
        try:
            outcome = self.executor.execute(grant(request, approved))
        except GrantError:
            line = self.audit.append("denied", actor="executor", request_id=request.id, reason="grant_error")
            outcome = Outcome("denied", "grant_error", line)
        text = RESULT_KO.get(outcome.status, outcome.status)
        if outcome.reason:
            text += f"({outcome.reason})"
        anchor = f" · 감사 {AuditLog.anchor(outcome.line)}" if outcome.line else ""
        self.notifier.update_request(request, message, f"{text}{anchor}")
        log.info("request %s: %s%s", request.id, outcome.status, f" ({outcome.reason})" if outcome.reason else "")
        return outcome

    def reject(self, request_id: str, who: Approver) -> Outcome:
        found = self._pending(request_id)
        if isinstance(found, str):
            return Outcome("denied", found)
        request, message = found
        reason = self._authorized(who, message)
        if reason:
            line = self.audit.append("approval_refused", actor=who.actor, request_id=request.id, reason=reason)
            return Outcome("denied", reason, line)
        line = self.audit.append("rejected", actor=who.actor, request_id=request.id)
        self.notifier.update_request(request, message, f"거부됨 · 감사 {AuditLog.anchor(line)}")
        return Outcome("rejected", line=line)

    # ---- 만료 ----
    def sweep(self) -> int:
        now = self.clock()
        lines = self.audit.lines()
        expired = 0
        for request_id in self.store.ids():
            if state_of(lines, request_id) not in PENDING:
                continue
            stored = self.store.load(request_id)
            if stored is None or not stored[0].expired(now):
                continue
            line = self.audit.append("expired", actor="executor", request_id=request_id)
            self.notifier.update_request(stored[0], stored[1], f"만료됨 · 감사 {AuditLog.anchor(line)}")
            log.info("request %s: expired", request_id)
            expired += 1
        return expired

    # ---- 긴급 중단·재개 ----
    def stop(self, who: Approver, reason: str) -> None:
        """중단은 Slack 버튼(승인자 본인)과 CLI 둘 다. 대기 요청은 모두 취소."""
        if who.kind == "slack" and (self.slack is None or who.user != self.slack.member_id):
            self.audit.append("denied", actor=who.actor, request_id=None, reason="not_approver_for_stop")
            return
        if not self.store.kill_engaged():
            self.store.engage_kill(reason, who.actor, self.clock())
        self.audit.append("kill_switch_on", actor=who.actor, reason=reason[:200])
        lines = self.audit.lines()
        for request_id in self.store.ids():
            if state_of(lines, request_id) in PENDING:
                stored = self.store.load(request_id)
                line = self.audit.append("cancelled", actor="executor", request_id=request_id, reason="kill_switch")
                if stored:
                    self.notifier.update_request(stored[0], stored[1], f"취소됨(긴급 중단) · 감사 {AuditLog.anchor(line)}")
        self.notifier.notice("긴급 중단: 조치 실행을 멈췄다. 재개는 PC 에서 'resume --confirm'")

    def resume(self, who: Approver) -> bool:
        """재개는 PC CLI 만(U5 계획 D7)."""
        if who.kind != "cli" or who.user != self.cli_user:
            self.audit.append("denied", actor=who.actor, request_id=None, reason="resume_cli_only")
            return False
        self.store.release_kill()
        self.audit.append("kill_switch_off", actor=who.actor)
        self.notifier.notice("긴급 중단 해제: 조치 실행을 다시 받는다")
        return True

    # ---- 받은편지함 ----
    def process_inbox(self) -> int:
        handled = 0
        for path, item in self.store.take():
            try:
                self._dispatch(item)
            except Exception:  # 파일 하나가 실행기를 멈추지 않게. 기록하고 지운다
                log.exception("inbox item failed: %s", path.name)
                self.audit.append("proposal_dropped", actor="executor", request_id=None, reason="inbox_error")
            finally:
                path.unlink(missing_ok=True)
            handled += 1
        return handled

    def _stale(self, proposed_at: Any) -> bool:
        """응답기 제안의 시각이 만료 시간보다 오래됐나. 시각이 없으면(사람 CLI) 오래되지 않은 것으로 본다."""
        if proposed_at is None:
            return False
        try:
            moment = datetime.fromisoformat(str(proposed_at))
        except ValueError:
            return True
        if moment.tzinfo is None:
            return True
        return (self.clock() - moment).total_seconds() > self.cfg.expiry_seconds

    def _dispatch(self, item: dict[str, Any] | None) -> None:
        if item is None:
            self.audit.append("proposal_dropped", actor="executor", request_id=None, reason="unreadable_inbox_file")
            return
        kind = item.get("kind")
        user = str(item.get("user", ""))
        # 연습 구역 제안은 종류 이름이 다르다. 구역 칸만 더하면 이 구분을 모르는 옛 실행기가 실데이터 요청으로 만든다(모르는 종류는 버린다)
        if kind in ("proposal", "replay_proposal"):
            origin = str(item.get("origin", ""))
            if not (origin.startswith("ai:") or origin.startswith("cli:")):
                self.audit.append("proposal_dropped", actor="executor", request_id=None, reason="bad_origin")
                return
            if self._stale(item.get("proposed_at")):
                # 실행기가 꺼져 있던 사이 쌓인 제안은 요청으로 만들지 않는다(알람 상황이 이미 바뀌었다)
                self.audit.append("proposal_dropped", actor=origin, request_id=None, reason="stale")
                return
            self.propose(item.get("proposal") or {}, origin, "replay" if kind == "replay_proposal" else "real")
        elif kind == "approve":
            self.approve(str(item.get("request_id", "")), Approver("cli", user))
        elif kind == "reject":
            self.reject(str(item.get("request_id", "")), Approver("cli", user))
        elif kind == "stop":
            self.stop(Approver("cli", user), str(item.get("reason", "")))
        elif kind == "resume":
            self.resume(Approver("cli", user))
        else:
            self.audit.append("proposal_dropped", actor="executor", request_id=None, reason="unknown_inbox_kind")
