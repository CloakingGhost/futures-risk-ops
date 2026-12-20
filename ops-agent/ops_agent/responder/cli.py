"""python -m ops_agent.responder

  (옵션 없음)          상주: poll_seconds 마다 Alertmanager 를 읽고, 새 발생을 조사해 Slack 에 올린다(SLACK_AI_WEBHOOK 필요)
  --once               위를 한 번만
  --once --dry-run     모델을 부르지 않고 한 번 읽기: 대상 알람 수, 걸린 시간, 할 일 계획만 출력(상태 파일을 바꾸지 않는다)
  --fixture F          폴링 대신 Alertmanager 모양 JSON 파일. 시작 시각은 '지금-60초'로 옮긴다. 실제 claude 로 조사한다.
                       상태 파일을 쓰지 않는다(상한도 세지 않는다)
  --fixture F --dry-run  위와 같고 Slack 대신 화면에 출력한다(웹훅 없어도 됨)
  --claude PATH        claude 대신 쓸 실행 파일(시험용 가짜). .py 면 지금 파이썬으로 실행한다
  --data-dir DIR       기록·상태 폴더(기본 %LOCALAPPDATA%\\margin-watch\\responder)
  --log-file FILE      로그를 stderr 대신 이 파일에 덧붙인다(예약 작업 래퍼 run-responder.ps1 이 쓴다)
  --target replay      리플레이 연습(U6): Replay* 알람만, MCP 는 margin-watch-replay 만 읽음, 상태·상한·기록 따로,
                       보고는 파일(+ SLACK_AI_WEBHOOK 이 있으면 [연습용] 을 붙여 #alerts), 제안 조치는 실행기에 넘기지 않음(responder/replay.py)
"""

from __future__ import annotations

import argparse
import dataclasses
import logging
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ops_agent.common import KST
from ops_agent.redact import redact
from ops_agent.actions.store import Store
from ops_agent.actions.store import default_data_dir as actions_data_dir
from ops_agent.responder import batch, closing, config, investigate, poll, prompt, propose, replay, schema, slack, verify
from ops_agent.responder.state import State, append_run, default_data_dir

log = logging.getLogger("ops_agent.responder")

RETRY = frozenset({"schema", "timeout", "error"})  # 1회 다시 요청. 한도·로그인·경계 위반은 다시 하지 않는다
THROTTLED = frozenset({"cap_hour", "cap_day", "late", "queue"})
POLL_BACKOFF_MAX = 300


def utc_now() -> datetime:
    return datetime.now(timezone.utc)

SENT_AT_ONCE = frozenset({"CollectorNoTradeInSession"})  # kube-prometheus-stack-values.yaml 의 group_wait: 0s


class Responder:
    def __init__(
        self,
        cfg: config.Config,
        state: State,
        data_dir: Path,
        *,
        claude: list[str],
        send: Callable[[str], bool],
        clock: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], None] = time.sleep,
        investigator: Callable[..., investigate.Outcome] = investigate.investigate,
        version: str = "unknown",
        record: bool = True,
        actions_store: Store | None = None,
        replay_mode: bool = False,
        audit_dir: Path | None = None,
    ) -> None:
        self.cfg, self.state, self.data_dir = cfg, state, data_dir
        self.claude, self.send, self.clock, self.sleep = claude, send, clock, sleep
        self.investigator, self.version, self.record = investigator, version, record
        # 제안 조치를 넣을 실행기 받은편지함(U5). None 이면 제안을 넘기지 않는다(보고에 '실행기 연결 안 됨')
        self.actions_store = actions_store
        # 리플레이 연습(U6): 제안을 실행기에 넘기지 않는다(actions_store 를 무시한다)
        self.replay_mode = replay_mode
        if replay_mode:
            self.actions_store = None
        # 종료 보고에 넣을 승인 조치를 찾는 감사 로그(읽기만). None 이면 조치 없이 쓴다
        self.audit_dir = audit_dir

    def handle(self, alerts: list[poll.Alert]) -> None:
        now = self.clock()
        self.state.prune(now)
        self._close({alert.key for alert in alerts}, now)
        new = [alert for alert in alerts if not self.state.is_seen(alert.key)]
        if any(propose.crash_loop(alert) for alert in alerts):
            # 같은 사고로 곧 ⑦(반복 재시작)도 울린다. 조사와 보고를 두 번 하지 않는다
            same = [a for a in new if a.name == "PodRestartingRepeatedly" and a.labels.get("container") == "collector"]
            if same:
                log.info("same incident as the crash loop already being handled: alerts=PodRestartingRepeatedly")
                self.state.mark_seen([alert.key for alert in same], now)
                self.state.save()
                new = [alert for alert in new if alert not in same]
        if not new:
            return
        # 조사 전에 먼저 '봤다'고 적는다: 조사 중에 응답기가 죽어도 같은 발생을 다시 조사하지 않는다
        self.state.mark_seen([alert.key for alert in new], now)
        self.state.save()
        if self.replay_mode:
            # 실 알람은 Alertmanager 가 바로 Slack 에 올리지만 연습 알람은 그 길을 막아 두었다. 그래서 조사 전에 여기서 올린다
            for alert in new:
                self.send(replay.alert_text(alert))
        plans = batch.plan(
            new,
            now,
            batch_seconds=self.cfg.batch_seconds,
            late_minutes=self.cfg.late_minutes,
            queue_max=self.cfg.queue_max,
        )
        for item in plans:
            if item.kind == "investigate":
                self._investigate(item.alerts, seen_at=now)
            else:
                self._notice(item.kind, item.alerts)

    def _close(self, firing: set[str], now: datetime) -> None:
        """조사했던 알람이 모두 풀렸으면 종료 보고를 한 번 올린다. 보내지 못하면 다음 폴링에 다시 한다."""
        if not self.state.open:
            return
        env = "replay" if self.replay_mode else "real"
        for item in list(self.state.open):
            if not closing.due(item, firing, now):
                continue
            start = datetime.fromisoformat(item["starts_at"])
            done = closing.executions(self.audit_dir, env, start, now)
            message = closing.report(item, done, self.cfg.runbook_base)
            if not self.send(message):
                continue
            self.state.open.remove(item)
            log.info("closing report: alerts=%s actions=%d", ",".join(item["alerts"]), len(done))
            if self.record:
                append_run(self.data_dir, {"alerts": item["alerts"], "starts_at": item["starts_at"], "gone_at": _kst(datetime.fromisoformat(item["gone_since"])),
                                           "posted_at": _kst(self.clock()), "actions": len(done), "target": env, "message": message},
                           self.clock(), kind="closed")
        self.state.save()  # 올린 것을 바로 지워 둔다. 응답기를 다시 켜도 두 번 올리지 않는다

    def _notice(self, kind: str, alerts: tuple[poll.Alert, ...], reason: str = "") -> bool:
        names = ",".join(alert.name for alert in alerts)
        if kind in THROTTLED:
            if not self.state.take_notice(kind, self.clock()):
                log.info("notice skipped (already sent within an hour): kind=%s alerts=%s", kind, names)
                return False
            self.state.save()
        log.info("notice: kind=%s alerts=%s", kind, names)
        return self.send(slack.format_notice(alerts, kind, self.cfg.runbook_base, reason))

    def _wait_for_original_alert(self, alerts: tuple[poll.Alert, ...]) -> None:
        """Alertmanager 의 원래 알람(group_wait 30초)이 먼저 가도록 시작 뒤 min_post_delay_seconds 까지 기다린다.

        ① 은 모으지 않고 바로 보내므로(group_wait 0초) 기다리지 않는다.
        """
        if all(alert.name in SENT_AT_ONCE for alert in alerts):
            return
        due = min(alert.starts_at for alert in alerts) + timedelta(seconds=self.cfg.min_post_delay_seconds)
        wait = (due - self.clock()).total_seconds()
        if wait > 0:
            self.sleep(wait)

    def _investigate(self, alerts: tuple[poll.Alert, ...], seen_at: datetime) -> None:
        names = tuple(dict.fromkeys(alert.name for alert in alerts))
        starts_at = min(alert.starts_at for alert in alerts)
        record: dict[str, Any] = {
            "alerts": list(names),
            "fingerprints": [alert.fingerprint for alert in alerts],
            "drill": any(alert.drill for alert in alerts),
            "starts_at": _kst(starts_at),
            "seen_at": _kst(seen_at),
            "model": self.cfg.model,
            "claude_version": self.version,
            "target": "replay" if self.replay_mode else "real",
        }
        now = self.clock()
        cap = self.state.cap_reason(now, self.cfg.max_per_hour, self.cfg.max_per_day)
        if cap:
            self._notice(f"cap_{cap}", alerts)
            self._write({**record, "status": f"cap_{cap}"})
            return
        self.state.add_run(now)
        self.state.save()
        record["started_at"] = _kst(now)
        outcome = investigate.Outcome(status="error")
        attempts = []
        for _ in range(2):
            text = prompt.build(alerts, self.clock(), self.cfg.lookback_minutes, replay=self.replay_mode)
            outcome = self.investigator(
                text,
                claude=self.claude,
                model=self.cfg.model,
                schema=schema.json_schema(self.cfg.alerts),
                data_dir=self.data_dir,
                timeout=self.cfg.timeout_seconds,
            )
            attempts.append(
                {
                    "status": outcome.status,
                    "elapsed": outcome.elapsed,
                    "turns": outcome.turns,
                    "duration_ms": outcome.duration_ms,
                    "usage": outcome.usage,
                    "tool_calls": len(outcome.calls),
                    "detail": outcome.detail,
                }
            )
            log.info(
                "investigation: alerts=%s status=%s elapsed=%.1fs turns=%s tool_calls=%d",
                ",".join(names),
                outcome.status,
                outcome.elapsed,
                outcome.turns,
                len(outcome.calls),
            )
            if outcome.status not in RETRY:
                break
        record["finished_at"] = _kst(self.clock())
        record["attempts"] = attempts
        record["status"] = outcome.status
        if outcome.status == "ok" and outcome.report is not None:
            checked = verify.verify(outcome.report, outcome.calls, names)
            if self.replay_mode:
                proposal = propose.decide(checked, alerts)
                proposal_text = replay.proposal_line(proposal)
            else:
                proposal = propose.submit(
                    propose.decide(checked, alerts), alerts, self.actions_store, record["started_at"], self.clock()
                )
                proposal_text = propose.line(proposal)
            message = slack.format_report(alerts, checked, self.cfg.runbook_base, proposal_text)
            record.update(
                proposal={"action": proposal.action, "target": proposal.target, "dropped": proposal.dropped,
                          "request_id": proposal.request_id, "drill": proposal.drill},
                dropped_evidence=checked.dropped_evidence,
                dropped_hypotheses=checked.dropped_hypotheses,
                runbook_corrected=checked.runbook_corrected,
                hypotheses=len(checked.report.hypotheses),
                # U7 평가 하네스가 채점에 쓴다. 저장소 밖 기록에만 남는다
                causes=[h.cause for h in checked.report.hypotheses],
                origin=checked.report.origin,
                runbook=checked.report.runbook,
                runbook_step=checked.report.runbook_step,
                manual_fix=checked.report.manual_fix.model_dump(),
            )
        elif outcome.status == "limit":
            message = slack.format_notice(alerts, "limit", self.cfg.runbook_base)
        else:
            message = slack.format_notice(alerts, "failed", self.cfg.runbook_base, outcome.status)
        self._wait_for_original_alert(alerts)
        posted = self.send(message)
        posted_at = self.clock()
        record["posted_at"] = _kst(posted_at) if posted else None
        record["first_report_seconds"] = round((posted_at - starts_at).total_seconds(), 1) if posted else None
        record["message"] = message  # 보고 본문. 저장소 밖 기록에만 남긴다(절대 규칙 3)
        self._write(record)
        self.state.open.append(closing.opened(alerts, record))
        self.state.save()

    def _write(self, record: dict[str, Any]) -> None:
        if self.record:
            append_run(self.data_dir, record, self.clock())


def _kst(moment: datetime) -> str:
    return moment.astimezone(KST).isoformat(timespec="seconds")


def claude_command(path: str | None) -> list[str]:
    if not path:
        return ["claude"]
    return [sys.executable, path] if path.endswith(".py") else [path]


def make_sender(webhook: str | None) -> Callable[[str], bool]:
    def send(text: str) -> bool:
        if webhook is None:  # dry-run: 화면에만
            print(text, flush=True)
            print("-" * 40, flush=True)
            return True
        try:
            slack.post(webhook, text)
        except slack.SlackError as error:
            log.error("%s", redact(str(error)))
            return False
        return True

    return send


def _shift_to_now(alerts: list[poll.Alert], now: datetime) -> list[poll.Alert]:
    """--fixture: 가장 이른 시작이 '지금-60초' 가 되게 옮긴다(파일의 시각이 오래돼 '늦어서 생략' 되지 않게)."""
    if not alerts:
        return alerts
    shift = now - timedelta(seconds=60) - min(alert.starts_at for alert in alerts)
    return [dataclasses.replace(alert, starts_at=alert.starts_at + shift) for alert in alerts]


def _replay_fetch(fetch: Callable[..., list[poll.Alert]]) -> Callable[..., list[poll.Alert]]:
    """리플레이: Replay* 이름으로 읽고 env=replay 인 것만 접두어를 떼서 돌려준다."""

    def fetch_replay(names: Any, **kwargs: Any) -> list[poll.Alert]:
        return replay.strip(fetch(replay.targets(names), **kwargs))

    return fetch_replay


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m ops_agent.responder", description="margin-watch alert responder")
    parser.add_argument("--once", action="store_true", help="one poll cycle, then exit")
    parser.add_argument("--dry-run", action="store_true", help="print instead of posting to Slack")
    parser.add_argument("--fixture", type=Path, help="Alertmanager-shaped JSON file instead of polling")
    parser.add_argument("--config", type=Path, default=config.DEFAULT_CONFIG)
    parser.add_argument("--claude", help="claude executable to use (tests use a fake)")
    parser.add_argument("--data-dir", type=Path, help="records and state (default under LOCALAPPDATA)")
    parser.add_argument("--log-file", type=Path, help="append logs to this file instead of stderr")
    parser.add_argument("--target", choices=("real", "replay"), default="real",
                        help="replay = drill environment margin-watch-replay (U6)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, *, fetch: Callable[..., list[poll.Alert]] = poll.fetch) -> int:
    args = _parse_args(argv)
    log_format = "%(asctime)s %(levelname)s %(message)s"
    if args.log_file:
        args.log_file.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(level=logging.INFO, format=log_format, filename=args.log_file, encoding="utf-8", force=True)
    else:
        logging.basicConfig(level=logging.INFO, format=log_format, stream=sys.stderr)
    try:
        cfg = config.load(args.config)
    except (config.ConfigError, OSError, ValueError) as error:
        log.error("cannot read config: %s", error)
        return 2
    is_replay = args.target == "replay"
    webhook = None
    if is_replay:
        # 실 보고와 같은 웹훅. 있으면 [연습용] 을 붙여 올리고 없으면 파일로만
        try:
            webhook = None if args.dry_run else replay.read_webhook()
        except slack.SlackError as error:
            log.error("%s", error)
            return 2
        replay.set_child_target()
        fetch = _replay_fetch(fetch)
    elif not args.dry_run:
        try:
            webhook = slack.read_webhook()
        except slack.SlackError as error:
            log.error("%s", error)
            return 2
    data_dir = args.data_dir or (replay.default_data_dir() if is_replay else default_data_dir())
    claude = claude_command(args.claude)

    if args.once and args.dry_run and not args.fixture:
        started = time.monotonic()
        try:
            alerts = fetch(cfg.alerts)
        except poll.PollError as error:
            log.error("poll failed: %s", error)
            return 1
        state = State(data_dir / "state.json")
        new = [alert for alert in alerts if not state.is_seen(alert.key)]
        plans = batch.plan(
            new, utc_now(), batch_seconds=cfg.batch_seconds, late_minutes=cfg.late_minutes, queue_max=cfg.queue_max
        )
        print(f"target alerts firing: {len(alerts)} (new: {len(new)}), poll took {time.monotonic() - started:.1f}s")
        for item in plans:
            print(f"  would {item.kind}: {', '.join(alert.name for alert in item.alerts)}")
        return 0

    version = investigate.claude_version(claude)
    sender = replay.make_sender(webhook, data_dir / "reports") if is_replay else make_sender(webhook)
    if args.fixture:
        try:
            body = args.fixture.read_text(encoding="utf-8")
            alerts = replay.parse(body, cfg.alerts) if is_replay else poll.parse_alerts(body, cfg.alerts)
        except (OSError, poll.PollError) as error:
            log.error("cannot read fixture: %s", error)
            return 2
        if not alerts:
            log.error("fixture has no target alert")
            return 2
        responder = Responder(
            cfg, State(None), data_dir, claude=claude, send=sender, version=version, record=not args.dry_run,
            actions_store=None if args.dry_run or is_replay else Store(actions_data_dir()), replay_mode=is_replay,
        )
        responder.handle(_shift_to_now(alerts, utc_now()))
        return 0

    state = State(data_dir / "state.json")
    responder = Responder(
        cfg, state, data_dir, claude=claude, send=sender, version=version,
        actions_store=None if is_replay else Store(actions_data_dir()), replay_mode=is_replay, audit_dir=actions_data_dir(),
    )
    log.info("responder started: target=%s model=%s claude=%s poll=%ss alerts=%d",
             args.target, cfg.model, version, cfg.poll_seconds, len(cfg.alerts))
    failures = 0
    last_count = -1
    while True:
        try:
            alerts = fetch(cfg.alerts)
        except poll.PollError as error:
            failures += 1
            log.warning("poll failed (%d in a row): %s", failures, error)
        else:
            failures = 0
            if len(alerts) != last_count:
                log.info("target alerts firing: %d", len(alerts))
                last_count = len(alerts)
            responder.handle(alerts)
        if args.once:
            return 0 if failures == 0 else 1
        time.sleep(min(POLL_BACKOFF_MAX, cfg.poll_seconds * (2 ** min(failures, 5))) if failures else cfg.poll_seconds)
