"""python -m ops_agent.actions <명령>

  run [--once] [--no-slack]          실행기: 받은편지함·만료 청소를 돌린다(감사 로그를 쓰는 유일한 프로세스)
  list                               요청과 상태(감사 로그 기준), 긴급 중단 여부
  propose ACTION TARGET --reason R [--drill] [--replay]
                                     사람이 요청을 만든다(그래도 승인이 필요하다). --drill 이면 서버 dry-run.
                                     --replay 면 연습 구역(margin-watch-replay)에서만 실행한다
  approve ID / reject ID             PC 에서 승인·거부(Slack 이 안 될 때). 실행기가 처리한다
  stop [--reason R]                  긴급 중단. 바로 켜지고(파일), 실행기가 대기 요청을 취소한다
  resume --confirm                   긴급 중단 해제(PC 에서만)
  verify-audit [--file F] [--check-approvals] [--anchor SEQ:HASH12]
                                     감사 로그 검증. 깨졌으면 종료 코드 1
  slack-check [--wait SECONDS]       Slack 연결 확인(합성 메시지 1건, 클릭 1회). 클러스터는 안 건드린다

공통: --data-dir DIR(기본 %LOCALAPPDATA%\\margin-watch\\actions), --config FILE, --log-file FILE
"""

from __future__ import annotations

import argparse
import getpass
import logging
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ops_agent.actions import audit as audit_mod
from ops_agent.actions import config as config_mod
from ops_agent.actions.audit import AuditError, AuditLog
from ops_agent.actions.executor import Executor
from ops_agent.actions.facts import read_facts
from ops_agent.actions.model import ACTIONS, REQUEST_ID
from ops_agent.actions.service import Daemon, LogNotifier, SlackIdentity
from ops_agent.actions.store import Store, default_data_dir, state_of

log = logging.getLogger("ops_agent.actions")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def cli_user() -> str:
    return getpass.getuser()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m ops_agent.actions", description="Approval-gated actions (U5)")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--config", type=Path, default=config_mod.DEFAULT_CONFIG)
    parser.add_argument("--log-file", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--once", action="store_true")
    run.add_argument("--no-slack", action="store_true")
    sub.add_parser("list")
    propose = sub.add_parser("propose")
    propose.add_argument("action", choices=sorted({action for action, _ in ACTIONS}))
    propose.add_argument("target", choices=sorted({target for _, target in ACTIONS}))
    propose.add_argument("--reason", required=True)
    propose.add_argument("--drill", action="store_true")
    propose.add_argument("--replay", action="store_true", help="run only in the drill environment margin-watch-replay")
    for name in ("approve", "reject"):
        sub.add_parser(name).add_argument("request_id")
    sub.add_parser("stop").add_argument("--reason", default="manual stop")
    sub.add_parser("resume").add_argument("--confirm", action="store_true")
    verify = sub.add_parser("verify-audit")
    verify.add_argument("--file", type=Path, action="append", default=None)
    verify.add_argument("--check-approvals", action="store_true")
    verify.add_argument("--anchor", default=None)
    sub.add_parser("slack-check").add_argument("--wait", type=float, default=120.0)
    return parser


def _logging(log_file: Path | None) -> None:
    handler: logging.Handler = logging.FileHandler(log_file, encoding="utf-8") if log_file else logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    # 실행기 로거만 바꾼다(같은 프로세스의 다른 ops_agent 로거·루트 로거는 건드리지 않는다)
    logger = logging.getLogger("ops_agent.actions")
    for old in logger.handlers[:]:
        old.close()
        logger.removeHandler(old)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def verify_audit(store: Store, files: list[Path] | None, check_approvals: bool, anchor: str | None) -> int:
    try:
        paths = files if files else sorted(store.audit_dir.glob(audit_mod.FILE_GLOB))
        lines = audit_mod.read_lines(paths)
    except (AuditError, OSError) as error:
        print(f"FAIL: {error}")
        return 1
    verdict = audit_mod.verify_lines(lines)
    if not verdict.ok:
        print(f"FAIL: audit chain broken at seq {verdict.bad_seq}: {verdict.reason}")
        return 1
    print(f"OK: {verdict.count} lines, last #{verdict.last_seq} {verdict.last_hash[:audit_mod.ANCHOR_CHARS]}")
    code = 0
    if check_approvals:
        problems = audit_mod.check_approvals(lines)
        executions = sum(1 for item in lines if item.get("event") == "executing")
        print(f"executions: {executions}, without valid approval: {len(problems)}")
        for problem in problems:
            print(f"FAIL: {problem}")
        code = 1 if problems else code
    if anchor:
        seq_text, _, prefix = anchor.partition(":")
        if not seq_text.isdigit() or not prefix or not audit_mod.check_anchor(lines, int(seq_text), prefix):
            print(f"FAIL: anchor {anchor} not found (log rewritten or truncated?)")
            code = 1
        else:
            print(f"OK: anchor {anchor} matches")
    return code


def slack_check_command(wait: float) -> int:
    """결과는 참·거짓만 찍는다. Slack 오류는 오류 코드만(토큰·ID 는 찍지 않는다)."""
    from ops_agent.actions import slack_app

    try:
        result = slack_app.slack_check(wait)
    except slack_app.SlackSetupError as error:
        print(f"FAIL: {error}")
        return 1
    except Exception as error:  # slack_sdk 오류: 코드만
        code = getattr(getattr(error, "response", None), "get", lambda *_: None)("error")
        print(f"FAIL: slack error {code or type(error).__name__}")
        return 1
    for name, value in result.__dict__.items():
        shown = value if isinstance(value, str) else ("yes" if value else "no")
        print(f"{name}: {shown or '-'}")
    print("OK: slack approval path works" if result.ok else "FAIL: slack check did not pass")
    return 0 if result.ok else 1


def _list(store: Store) -> int:
    try:
        lines = audit_mod.read_lines(sorted(store.audit_dir.glob(audit_mod.FILE_GLOB)))
    except AuditError as error:
        print(f"FAIL: {error}")
        return 1
    print(f"kill switch: {'ON' if store.kill_engaged() else 'off'}")
    for request_id in store.ids():
        stored = store.load(request_id)
        if stored is None:
            continue
        request = stored[0]
        drill = (" [replay]" if request.env == "replay" else "") + (" [drill]" if request.drill else "")
        print(f"{request.id} {request.action} {request.target}{drill} state={state_of(lines, request.id)} "
              f"expires={request.expires_at} origin={request.origin}")
    return 0


def token_keeper(settings: Any, data_dir: Path, now: datetime, refresher: Any = None) -> Any:
    """회전 토큰이면 TokenKeeper 를 만들고, 필요하면 붙기 전에 갱신한다. 회전 설정이 없으면 None.

    갱신이 실패해도 Slack 을 끄지 않는다: 가진 토큰으로 붙어 보고, 루프가 10분 뒤 다시 갱신한다."""
    from ops_agent.actions import slack_token

    rotation = slack_token.read_rotation()
    if rotation is None:
        return None
    kwargs = {"refresher": refresher} if refresher is not None else {}
    keeper = slack_token.TokenKeeper(rotation, settings.app_token, data_dir, **kwargs)
    if keeper.due(now):
        try:
            keeper.refresh(now)
        except slack_token.TokenRotationError as error:
            log.error("slack token rotation failed at start: %s", error)
    return keeper


def rotate_if_due(slack: Any, now: datetime) -> None:
    """루프에서 부른다. 만료가 가까우면 새 토큰을 받아 다음 재연결부터 쓰게 한다."""
    keeper = getattr(slack, "keeper", None) if slack is not None else None
    if keeper is None or not keeper.due(now):
        return
    from ops_agent.actions.slack_token import TokenRotationError

    try:
        slack.receiver.use_app_token(keeper.refresh(now))
    except TokenRotationError as error:
        log.error("slack token rotation failed: %s; retrying in 10 minutes (CLI approval still works)", error)


def slack_runtime(disabled: bool, data_dir: Path | None = None, now: datetime | None = None) -> Any:
    """Slack 을 붙인다. 설정이 없거나 연결이 안 되면 None(그래도 실행기는 CLI 승인으로 돈다)."""
    if disabled:
        log.info("slack disabled by --no-slack; approve with the CLI")
        return None
    from dataclasses import replace

    from ops_agent.actions import slack_app, slack_token

    try:
        settings = slack_app.read_settings()
        keeper = token_keeper(settings, data_dir, now) if data_dir is not None and now is not None else None
        if keeper is not None:
            settings = replace(settings, app_token=keeper.app_token)
        runtime = slack_app.connect_runtime(settings)
        runtime.keeper = keeper
        runtime.receiver.start()
    except slack_token.TokenRotationError as error:
        log.warning("slack disabled: %s; approve with the CLI", error)
        return None
    except slack_app.SlackSetupError as error:
        log.warning("slack disabled: %s; approve with the CLI", error)
        return None
    except Exception as error:  # noqa: BLE001 - slack_sdk 오류는 코드만
        log.error("slack disabled: connection failed (%s); approve with the CLI", slack_app._error_code(error))
        return None
    log.info("slack connected: approvals channel ready")
    return runtime


def build_daemon(cfg: config_mod.Config, store: Store, clock: Callable[[], datetime], slack: Any = None) -> Daemon:
    try:
        audit = AuditLog(store.audit_dir, clock)
    except AuditError:
        # 체인이 깨졌으면 원인을 찾기 전까지 실행하지 않는다: 중단 상태로 시작
        store.engage_kill("audit chain broken at start", "executor", clock())
        raise
    executor = Executor(cfg, store, audit, clock=clock, facts=read_facts, sleep=time.sleep)
    if slack is None:
        return Daemon(cfg, store, audit, executor, LogNotifier(), clock=clock, facts=read_facts, cli_user=cli_user())
    identity = SlackIdentity(member_id=slack.settings.member_id, channel=slack.settings.channel, bot_id=slack.bot_id)
    return Daemon(cfg, store, audit, executor, slack.notifier, clock=clock, facts=read_facts, slack=identity,
                  cli_user=cli_user())


def main(argv: list[str] | None = None, *, clock: Callable[[], datetime] = utc_now) -> int:
    args = _parser().parse_args(argv)
    _logging(args.log_file)
    if args.command == "slack-check":  # 데이터 폴더를 쓰지 않는다
        return slack_check_command(args.wait)
    store = Store(args.data_dir or default_data_dir())
    store.data_dir.mkdir(parents=True, exist_ok=True)
    command = args.command

    if command == "verify-audit":
        return verify_audit(store, args.file, args.check_approvals, args.anchor)
    if command == "list":
        return _list(store)
    if command == "stop":
        # 실행기가 꺼져 있어도 바로 막히게 파일부터. 감사 줄과 대기 요청 취소는 실행기가 한다
        store.engage_kill(args.reason, f"cli:{cli_user()}", clock())
        store.put("stop", {"user": cli_user(), "reason": args.reason}, clock())
        print("kill switch ON (the daemon records it and cancels pending requests)")
        return 0
    if command == "resume":
        if not args.confirm:
            print("refused: add --confirm to resume actions", file=sys.stderr)
            return 2
        store.put("resume", {"user": cli_user()}, clock())
        print("resume requested (the daemon clears the kill switch)")
        return 0
    if command in ("approve", "reject"):
        if not REQUEST_ID.fullmatch(args.request_id):
            print("refused: request id is 8 lowercase hex characters", file=sys.stderr)
            return 2
        store.put(command, {"user": cli_user(), "request_id": args.request_id}, clock())
        print(f"{command} queued for {args.request_id}")
        return 0
    if command == "propose":
        proposal = {"action": args.action, "target": args.target, "why": args.reason, "drill": args.drill, "alerts": []}
        store.put("replay_proposal" if args.replay else "proposal", {"origin": f"cli:{cli_user()}", "proposal": proposal}, clock())
        print(f"proposal queued: {args.action} {args.target}{' (replay)' if args.replay else ''}{' (drill)' if args.drill else ''}")
        return 0

    cfg = config_mod.load(args.config)
    slack = slack_runtime(args.no_slack, store.data_dir, clock())
    try:
        daemon = build_daemon(cfg, store, clock, slack)
    except AuditError as error:
        log.error("audit chain is broken; kill switch engaged: %s", error)
        if slack is not None:
            slack.receiver.close()
        return 1
    daemon.audit.append("daemon_started", actor="executor", slack=slack is not None)
    log.info("actions daemon started: data=%s collector_actions=%s", store.data_dir, cfg.collector_actions_enabled)
    last_sweep = 0.0
    try:
        while True:
            if slack is not None:
                from ops_agent.actions.slack_app import dispatch_click

                for payload in slack.receiver.drain():
                    log.info("slack click: %s", dispatch_click(daemon, payload))
            daemon.process_inbox()
            if time.monotonic() - last_sweep >= cfg.sweep_seconds or args.once:
                rotate_if_due(slack, clock())
                daemon.sweep()
                last_sweep = time.monotonic()
            if args.once:
                return 0
            time.sleep(cfg.inbox_seconds)
    except KeyboardInterrupt:
        return 0
    finally:
        daemon.audit.append("daemon_stopped", actor="executor")
        if slack is not None:
            slack.receiver.close()
