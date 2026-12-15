"""응답기 리플레이 모드(U6 D5): python -m ops_agent.responder --target replay

- 알람: Alertmanager 에서 `Replay` + 실 알람 이름이고 라벨 env=replay 인 것만 읽고, 조사·보고에는 접두어를 뗀 이름을 쓴다(런북·힌트가 같다).
- MCP: 자식 프로세스(claude, MCP 서버)에 MW_TARGET_NAMESPACE=margin-watch-replay 를 넘겨 리플레이 네임스페이스만 읽게 한다.
- 상태·상한·기록은 따로(%LOCALAPPDATA%\\margin-watch\\replay\\responder). 실 응답기의 상한을 쓰지 않는다.
- 보고: reports/ 에 파일로 남기고, SLACK_REPLAY_WEBHOOK 이 있으면 `[리플레이]` 를 붙여 그 채널(#replay)에도 올린다.
  실 웹훅(SLACK_AI_WEBHOOK)은 읽지 않는다.
- 제안 조치: 보고에만 적고 실행기 받은편지함에 넣지 않는다(리플레이는 실행기와 무관하다).
"""

from __future__ import annotations

import dataclasses
import logging
import os
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path

from ops_agent import kube
from ops_agent.common import KST
from ops_agent.redact import redact
from ops_agent.responder import poll, propose, slack
from ops_agent.responder.state import default_data_dir as real_data_dir

log = logging.getLogger("ops_agent.responder")

PREFIX = "Replay"
WEBHOOK_VAR = "SLACK_REPLAY_WEBHOOK"
MARK = "[리플레이]"


def targets(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(PREFIX + name for name in names)


def strip(alerts: Iterable[poll.Alert]) -> list[poll.Alert]:
    """Replay* 이고 env=replay 인 것만, 이름에서 접두어를 뗀다."""
    out = []
    for alert in alerts:
        if alert.name.startswith(PREFIX) and alert.labels.get("env") == "replay":
            out.append(dataclasses.replace(alert, name=alert.name[len(PREFIX):]))
    return out


def fetch(names: Iterable[str], **kwargs) -> list[poll.Alert]:
    return strip(poll.fetch(targets(names), **kwargs))


def parse(body: str, names: Iterable[str]) -> list[poll.Alert]:
    return strip(poll.parse_alerts(body, targets(names)))


def default_data_dir() -> Path:
    return real_data_dir().parent / "replay" / "responder"


def set_child_target(environ: dict[str, str] | os._Environ[str] = os.environ) -> None:
    """claude 와 MCP 서버가 이 값을 물려받아 리플레이 네임스페이스만 읽는다."""
    environ[kube.TARGET_ENV] = kube.REPLAY_NAMESPACE


def read_webhook(environ: dict[str, str] | os._Environ[str] = os.environ) -> str | None:
    """없으면 None(파일로만 남긴다). 있는데 https 가 아니면 시작 단계에서 실패. 값은 오류에 넣지 않는다."""
    value = environ.get(WEBHOOK_VAR, "").strip()
    if not value:
        return None
    if not value.startswith("https://"):
        raise slack.SlackError(f"{WEBHOOK_VAR} must be an https URL")
    return value


def make_sender(webhook: str | None, reports: Path, *, echo: bool = True,
                clock: Callable[[], datetime] = lambda: datetime.now(KST)) -> Callable[[str], bool]:
    """보고를 reports/<KST 시각>.md 로 쓰고, 웹훅이 있으면 올린다. 파일을 쓰면 성공으로 본다."""

    def send(text: str) -> bool:
        message = f"{MARK} {text}"
        reports.mkdir(parents=True, exist_ok=True)
        stamp = clock().astimezone(KST).strftime("%Y%m%d-%H%M%S-%f")
        (reports / f"{stamp}.md").write_text(message + "\n", encoding="utf-8")
        if echo:
            print(message, flush=True)
            print("-" * 40, flush=True)
        if webhook is not None:
            try:
                slack.post(webhook, message)
            except slack.SlackError as error:
                log.error("%s", redact(str(error)))
        return True

    return send


def proposal_line(proposal: propose.Proposal) -> str:
    """제안은 보고에만 적는다. 실행기에 넘기지 않는다는 것을 같이 쓴다."""
    if proposal.none:
        return "*제안 조치* 없음"
    label = propose.ACTIONS[(proposal.action, proposal.target)].label
    if proposal.dropped:
        return f"*제안 조치* 버림: {label}({propose.REASON_KO.get(proposal.dropped, proposal.dropped)})"
    why = f" — {slack.escape(proposal.why)}" if proposal.why else ""
    return (f"*제안 조치* {label} (근거: 후보 {proposal.shown_number}){why}\n"
            "_리플레이 연습: 보고에만 적고 실행기에 넘기지 않는다(승인 요청 없음)._")
