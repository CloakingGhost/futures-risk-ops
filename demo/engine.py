"""버튼과 주기 갱신을 잇는 부분. 바깥 일은 world 에, 계산은 pipeline 에 맡긴다.

규칙:
- 재생 파일이 합성이라고 확인되지 않으면 가격·알람·보고·점수를 내보내지 않고 버튼을 잠근다(절대 규칙 3).
- 한 번에 하나만 넣는다. 앞 알람이 아직 울리면 넣지 않는다(같은 알람은 다시 시작하지 않아 화면이 기다리기만 한다). 반복 재시작(⑦)만 남았으면 넣는다.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from ops_agent.redact import redact

from pipeline import (ACTION_KO, BUTTONS, EXIT_KO, REQUEST_BAD, REQUEST_DONE, REVERT_KO, SCENARIOS, PriceTrack, Run, clock_text, collector_state,
                      mw_eval, past_rounds, report_lines, run_score, steps)

log = logging.getLogger("demo")

POLL_SECONDS = 3          # 임의. 체결 1초 약 4건이라 3초면 선이 이어진다
VIEWER_SECONDS = 30       # 화면을 이만큼 안 보고 진행 중인 실행도 없으면 읽기를 멈춘다(임의)
SYNTHETIC_GRACE = 15      # 합성 확인을 '읽지 못한' 때만 앞 결과를 이만큼 믿는다(임의). '합성 아님'은 바로 잠근다
RUN_LIMIT = timedelta(minutes=45)  # 이보다 오래된 실행은 더 따라가지 않는다(알람 ⑦ 창 30분보다 길게, 임의)


class Refused(RuntimeError):
    """버튼을 받아들이지 않은 이유(화면에 그대로 보인다)."""


class Engine:
    def __init__(self, world: Any, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 spawn: Callable[[Callable[[], None]], None] | None = None) -> None:
        self.world, self.clock = world, clock
        self.spawn = spawn or (lambda job: threading.Thread(target=job, daemon=True).start())
        self.lock = threading.RLock()
        self.run: Run | None = None
        self.track = PriceTrack()
        self.firing: list[dict[str, Any]] = []
        self.replicas: tuple[int, int] | None = None
        self.ok = False            # 합성 데이터라고 확인됨
        self.ok_at: datetime | None = None
        self.env = "연습 구역을 확인하는 중"
        self.cap: str | None = None
        self.seen_at: datetime | None = None
        self.unapproved_before = 0
        self.rounds: list[dict[str, Any]] = []
        self.rounds_at = 0.0

    # ---- 읽기 ----
    def _check_synthetic(self) -> bool:
        now = self.clock()
        try:
            ok = self.world.synthetic()
            env = "합성 데이터 확인됨" if ok else "재생 파일이 합성이 아니거나 확인할 수 없어 화면을 잠갔다"
        except Exception as error:  # noqa: BLE001 - 어떤 오류든 확인 못 한 것
            log.info("synthetic check failed: %s", type(error).__name__)
            ok = self.ok and self.ok_at is not None and (now - self.ok_at).total_seconds() < SYNTHETIC_GRACE
            env = self.env if ok else "연습 구역이 떠 있지 않다(deploy/replay/up.sh --data synthetic)"
            with self.lock:
                self._set_env(ok, env)
            return ok
        with self.lock:
            self._set_env(ok, env)
            if ok:
                self.ok_at = now
        return ok

    def _set_env(self, ok: bool, env: str) -> None:
        self.ok, self.env = ok, env
        if not ok:
            self.track.clear()
            self.firing = []
            self.replicas = None

    def poll(self) -> None:
        """한 번 읽고 실행을 한 걸음 진행한다."""
        if not self._check_synthetic():
            return
        price, replicas = self.world.price(), self.world.replicas()
        try:
            firing = self.world.alerts()
        except Exception as error:  # noqa: BLE001 - 한 번 못 읽은 것으로 멈추지 않는다
            log.info("alert read failed: %s", type(error).__name__)
            firing = None
        now = self.clock()
        with self.lock:
            self.track.add(now, *(price or (None, None)))
            self.replicas = replicas
            if firing is not None:
                self.firing = firing
            run = self.run
        if run is not None and not run.error and now - run.inject_start < RUN_LIMIT:
            self._follow(run, now)

    def _follow(self, run: Run, now: datetime) -> None:
        expect = SCENARIOS[run.scenario]["expect"]
        if run.alert_start is None:
            hit = next((a for a in self.firing if a["name"] in expect and a["starts_at"] >= run.inject_start), None)
            if hit:
                run.alert_name, run.alert_start = hit["name"], hit["starts_at"]
        if run.alert_start and run.record is None:
            found = mw_eval.find_record(self.world.records(), expect, run.alert_start - timedelta(seconds=5))
            if found and (found.get("posted_at") or str(found.get("status", "")).startswith("cap_")):
                run.record = found
                self._request_at_once(run)
        if run.request_sent and run.request_state not in REQUEST_DONE | REQUEST_BAD:
            try:
                found_request = self.world.request(run.marker)
            except Exception as error:  # noqa: BLE001 - 실행기가 쓰는 중일 수 있다. 다음에 다시
                log.info("request read failed: %s", type(error).__name__)
                found_request = None
            if found_request:
                run.request_id, run.request_state, run.request_reason, approved_at = found_request
                # 시험 실행(dry-run)은 아무것도 바꾸지 않아서 복구의 시작이 아니다
                if run.recovery == "approve":
                    run.approved_at = None if run.request_state in REQUEST_BAD else approved_at
        if run.resolved is None and run.recover_from and run.alert_start:
            changed = self.track.changed_at
            quiet = {a["name"] for a in self.firing} <= mw_eval.WINDOW_ALERTS
            if run.traded_at is None and changed and changed > run.recover_from:
                run.traded_at = changed
            if run.traded_at and quiet:
                run.resolved = now
        if run.closing is None and run.record:
            run.closing = mw_eval.find_record(self.world.closings(), expect, run.alert_start - timedelta(seconds=5))
        if run.record:
            try:
                run.unapproved = max(0, self.world.unapproved() - self.unapproved_before)
            except Exception as error:  # noqa: BLE001
                log.info("audit read failed: %s", type(error).__name__)

    def _request_at_once(self, run: Run) -> None:
        """AI 제안이 나오면 곧바로 승인 요청을 Slack 에 올린다. 실제 환경과 같은 차례다(2026-12-19 사용자 결정)."""
        if run.proposal is None:
            return
        try:
            self.request_approval()
        except Refused as error:
            log.info("approval request not sent: %s", error)

    # ---- 버튼 ----
    def blocked(self) -> str:
        """지금 장애를 넣을 수 없는 이유. 넣을 수 있으면 빈 글."""
        run = self.run
        if not self.ok:
            return self.env
        if run and not run.error and run.inject_end is None:
            return "장애를 넣는 중"
        if run and not run.error and run.recovery != "self" and not (run.reverted or run.resolved):
            return "앞 장애가 아직 복구되지 않았다"
        # 반복 재시작(⑦)은 30분 창이라 고친 뒤에도 남는다. 어느 버튼도 이 알람 하나에만 기대지 않아 막지 않는다
        if any(a["name"] != "PodRestartingRepeatedly" for a in self.firing):
            return "앞 알람이 아직 울린다(재접속 알람은 최대 30분)"
        if self.cap:
            return "응답기 조사 수 상한(시간당 4·하루 10)에 닿았다"
        return ""

    def inject(self, scenario: str) -> None:
        if scenario not in BUTTONS:
            raise Refused("모르는 장애")
        if not self._check_synthetic():
            raise Refused(self.env)
        try:
            firing, cap = self.world.alerts(), self.world.cap(self.clock())
            before = self.world.unapproved()
        except Exception as error:  # noqa: BLE001 - 상태를 모르면 넣지 않는다
            raise Refused(f"지금 상태를 읽지 못해 넣지 않았다({type(error).__name__})") from None
        with self.lock:
            self.firing, self.cap = firing, cap
            reason = self.blocked()
            if reason:
                raise Refused(reason)
            now = self.clock()
            run = self.run = Run(id=f"demo-{now:%Y%m%d%H%M%S}", scenario=scenario, inject_start=now)
            self.unapproved_before = before

        def job() -> None:
            code, out = self._chaos(list(SCENARIOS[scenario]["inject"]))
            with self.lock:
                if code == 0:
                    run.inject_end = self.clock()
                else:
                    run.error = EXIT_KO.get(code, f"주입 실패(종료 코드 {code}): {redact(out)[-200:]}")

        self.spawn(job)

    def revert(self) -> None:
        with self.lock:
            run = self.run
            if run is None or run.recovery == "self":
                raise Refused("복구할 장애가 없다")
            if run.inject_end is None and not run.error:
                raise Refused("장애를 넣는 중이라 끝난 뒤에 복구한다")
            if run.reverting or run.reverted:
                raise Refused("이미 복구했다")
            if not run.can_revert:
                raise Refused("이 장애는 사람이 설정을 직접 고쳐 복구한다" if run.recovery == "human" else "이 장애는 승인한 조치로 복구한다")
            run.reverting, run.revert_error, run.revert_start = True, "", self.clock()

        def job() -> None:
            code, out = self._chaos(list(SCENARIOS[run.scenario]["revert"]))
            with self.lock:
                run.reverting = False
                if code == 0:
                    run.reverted = self.clock()
                else:
                    run.revert_error = f"복구 실패(종료 코드 {code}): {redact(out)[-200:]}"

        self.spawn(job)

    def _chaos(self, args: list[str]) -> tuple[int, str]:
        log.info("chaos: %s", " ".join(args))
        try:
            code, out = self.world.chaos(args)
        except Exception as error:  # noqa: BLE001 - 화면이 '넣는 중'에 멈추지 않게
            code, out = -1, type(error).__name__
        log.info("chaos exit %s", code)
        return code, out

    def request_approval(self) -> None:
        """AI 제안을 승인 요청으로 올린다. 보고가 오면 저절로 불리고, 거절·만료 뒤에는 버튼으로 다시 부른다.

        실행은 사람이 Slack 에서 승인해야만 된다. 응답기가 넘기는 것은 아니다(U6 결정 유지). 언제나 연습 구역 요청이다. 승인으로 끝나는 장애(D1)만 실제로 실행하고, 나머지는 서버 dry-run 이다.
        """
        with self.lock:
            run = self.run
            if run is None or run.proposal is None:
                raise Refused("AI 제안이 없다")
            if not run.can_request:
                raise Refused("이미 요청했다")
            if not self.ok:
                raise Refused(self.env)
            action, target = run.proposal
            run.request_sent, run.attempt = self.clock(), run.attempt + 1
            run.request_id = run.request_state = run.request_reason = ""
            marker, drill = run.marker, run.recovery != "approve"

        def job() -> None:
            try:
                sent = self.world.propose(action, target, f"[데모 {marker}] 연습 구역에서 AI 가 낸 제안(합성 데이터)", drill)
            except Exception as error:  # noqa: BLE001
                log.info("propose failed: %s", type(error).__name__)
                sent = False
            if not sent:
                with self.lock:
                    run.request_state, run.request_reason = "failed", "요청을 만들지 못함"

        self.spawn(job)

    # ---- 화면 ----
    def snapshot(self) -> dict[str, Any]:
        now = self.clock()
        self.seen_at = now
        if time.monotonic() - self.rounds_at > 60 or not self.rounds_at:
            self.rounds_at = time.monotonic()
            self.rounds = past_rounds(self.world.round_files())
        with self.lock:
            run, shown = self.run, self.ok
            changed = self.track.changed_at
            record_ok = shown and run is not None and run.report_ok
            return {
                "now": clock_text(now),
                "fake": self.world.fake,
                "env": {"ok": shown, "text": self.env},
                "blocked": self.blocked(),
                "scenarios": [{"id": sid, "title": SCENARIOS[sid]["title"], "text": text} for sid, text in BUTTONS.items()],
                "run": None if run is None else {
                    "scenario": run.scenario, "started": int(run.inject_start.timestamp() * 1000),
                    "can_revert": run.can_revert, "revert_text": REVERT_KO.get(run.scenario, ""),
                    "request_id": run.request_id},
                "steps": steps(run if shown or (run and run.error) else None, now),
                "price": {"points": self.track.points if shown else [],
                          "last": self.track.price if shown else None,
                          "silent": round((now - changed).total_seconds()) if shown and changed else None},
                "collector": collector_state(self.replicas, run) if shown else None,
                "alerts": [{"name": a["name"], "at": clock_text(a["starts_at"])} for a in self.firing] if shown else [],
                "report": report_lines(redact(str(run.record.get("message", "")))) if record_ok else [],
                "proposal": ({"text": ACTION_KO[run.proposal], "can_request": run.can_request, "real": run.recovery == "approve"}
                             if record_ok and run.proposal else None),
                "guide": {k: redact(v) for k, v in run.guide.items()} if record_ok and run.guide else None,
                "closing": report_lines(redact(str(run.closing.get("message", "")))) if shown and run and run.closing else [],
                "score": run_score(run) if shown else [],
                "rounds": self.rounds,
            }

    def wanted(self) -> bool:
        now = self.clock()
        run = self.run
        busy = run is not None and not run.finished and now - run.inject_start < RUN_LIMIT
        return busy or (self.seen_at is not None and (now - self.seen_at).total_seconds() < VIEWER_SECONDS)

    def loop(self, stop: threading.Event) -> None:
        while not stop.is_set():
            if self.wanted():
                try:
                    self.poll()
                except Exception:  # 한 번 실패해도 화면은 계속 돈다
                    log.exception("poll failed")
            stop.wait(POLL_SECONDS)
