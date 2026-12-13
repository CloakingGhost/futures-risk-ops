"""해시 체인 감사 로그(JSONL). 한 줄에 사건 하나, 줄마다 앞 줄의 해시를 넣는다(카드 Day 15 L71).

    hash = sha256(prev + "\\n" + 정규화 JSON(hash 칸을 뺀 줄))      첫 줄의 prev = "0" * 64

파일은 달마다 audit-YYYY-MM.jsonl(KST). 달이 바뀌어도 체인은 이어진다.
쓰는 것은 실행기 한 스레드뿐이다(service.Daemon). 검증은 verify_dir / check_approvals 가 한다.
체인은 중간을 고치거나 지우거나 순서를 바꾼 것을 잡는다. 끝을 잘라 내거나 전체를 다시 쓴 것은 PC 밖에 남긴
고정점(Slack 메시지의 '감사 #순번 해시12')과 대조해야 잡힌다(check_anchor).
토큰·웹훅·키·계좌번호·로그 원문은 넣지 않는다. 저장소 밖에 있고 저장소로 옮기지 않는다(절대 규칙 3).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ops_agent.actions.model import canonical, parse_utc
from ops_agent.common import KST

GENESIS = "0" * 64
FILE_GLOB = "audit-*.jsonl"
ANCHOR_CHARS = 12


class AuditError(RuntimeError):
    """감사 로그를 읽지 못했거나 체인이 깨졌다."""


def line_hash(prev: str, body: dict[str, Any]) -> str:
    return hashlib.sha256((prev + "\n" + canonical(body)).encode("utf-8")).hexdigest()


def _files(directory: Path) -> list[Path]:
    return sorted(directory.glob(FILE_GLOB))


def read_lines(paths: Iterable[Path]) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for path in paths:
        with path.open(encoding="utf-8", newline="") as handle:
            for number, raw in enumerate(handle, 1):
                if not raw.strip():
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    raise AuditError(f"{path.name}:{number}: not JSON") from None
                if not isinstance(item, dict):
                    raise AuditError(f"{path.name}:{number}: not an object")
                lines.append(item)
    return lines


@dataclass(frozen=True)
class Verdict:
    ok: bool
    count: int
    last_seq: int
    last_hash: str
    bad_seq: int | None = None
    reason: str = ""


def verify_lines(lines: list[dict[str, Any]]) -> Verdict:
    """순번이 1부터 이어지고, prev 가 앞 줄 hash 이고, hash 가 다시 계산한 값과 같은지."""
    prev, seq = GENESIS, 0
    for item in lines:
        expected = seq + 1
        got = item.get("seq")
        if got != expected:
            return Verdict(False, seq, seq, prev, bad_seq=expected, reason=f"sequence: expected {expected}, got {got}")
        if item.get("prev") != prev:
            return Verdict(False, seq, seq, prev, bad_seq=expected, reason="prev does not match the previous hash")
        body = {key: value for key, value in item.items() if key != "hash"}
        if item.get("hash") != line_hash(prev, body):
            return Verdict(False, seq, seq, prev, bad_seq=expected, reason="hash does not match the line")
        prev, seq = item["hash"], expected
    return Verdict(True, seq, seq, prev)


def verify_dir(directory: Path) -> Verdict:
    try:
        return verify_lines(read_lines(_files(directory)))
    except (AuditError, OSError) as error:
        return Verdict(False, 0, 0, GENESIS, bad_seq=None, reason=str(error))


def check_anchor(lines: list[dict[str, Any]], seq: int, hash_prefix: str) -> bool:
    """PC 밖에 남긴 '감사 #순번 해시12' 와 같은 줄이 있는가."""
    return any(item.get("seq") == seq and str(item.get("hash", "")).startswith(hash_prefix) for item in lines)


def check_approvals(lines: list[dict[str, Any]]) -> list[str]:
    """승인 없는 실행을 찾는다(SLO '승인 없는 변경 0건', 09_operations L24). 빈 목록이면 0건.

    실행(executed·executed_dry_run·failed 포함 '실제로 kubectl 을 부른 것' = executing)마다 앞에
    같은 요청의 approved 가 있고, 그 승인의 request_hash 가 executing 의 것과 같고, 승인 시각이 만료 전이며,
    executing 이 요청마다 한 번뿐이어야 한다.
    """
    problems: list[str] = []
    approved: dict[str, dict[str, Any]] = {}
    executing_seen: set[str] = set()
    for item in lines:
        event, request_id = item.get("event"), item.get("request_id")
        detail = item.get("detail") if isinstance(item.get("detail"), dict) else {}
        if event == "approved" and isinstance(request_id, str):
            approved.setdefault(request_id, item)
        elif event == "executing":
            where = f"seq {item.get('seq')} request {request_id}"
            if request_id in executing_seen:
                problems.append(f"{where}: executed twice")
            executing_seen.add(str(request_id))
            grant = approved.get(str(request_id))
            if grant is None:
                problems.append(f"{where}: no approval before execution")
                continue
            grant_detail = grant.get("detail") if isinstance(grant.get("detail"), dict) else {}
            if grant_detail.get("request_hash") != detail.get("request_hash"):
                problems.append(f"{where}: request changed after approval")
            try:
                if datetime.fromisoformat(grant["ts"]) >= parse_utc(str(detail.get("expires_at"))):
                    problems.append(f"{where}: approved after expiry")
            except (KeyError, ValueError):
                problems.append(f"{where}: unreadable approval or expiry time")
    return problems


class AuditLog:
    """덧붙이기 전용 쓰기. 열 때 체인을 검증하고, 깨져 있으면 AuditError(실행기는 중단 상태로 시작한다)."""

    def __init__(self, directory: Path, clock: Callable[[], datetime]) -> None:
        self.directory = directory
        self.clock = clock
        directory.mkdir(parents=True, exist_ok=True)
        verdict = verify_dir(directory)
        if not verdict.ok:
            raise AuditError(f"audit chain is broken at seq {verdict.bad_seq}: {verdict.reason}")
        self.last_seq, self.last_hash = verdict.last_seq, verdict.last_hash

    def lines(self) -> list[dict[str, Any]]:
        """파일에서 다시 읽고 체인을 확인한다. 실행기는 실행 직전에 메모리가 아니라 이것을 믿는다."""
        lines = read_lines(_files(self.directory))
        verdict = verify_lines(lines)
        if not verdict.ok:
            raise AuditError(f"audit chain is broken at seq {verdict.bad_seq}: {verdict.reason}")
        if verdict.last_seq != self.last_seq or verdict.last_hash != self.last_hash:
            raise AuditError("audit log changed outside the daemon")
        return lines

    def append(self, event: str, *, actor: str, request_id: str | None = None, **detail: Any) -> dict[str, Any]:
        now = self.clock().astimezone(KST)
        body: dict[str, Any] = {
            "seq": self.last_seq + 1,
            "ts": now.isoformat(timespec="seconds"),
            "event": event,
            "actor": actor,
            "request_id": request_id,
            "detail": detail,
            "prev": self.last_hash,
        }
        line = {**body, "hash": line_hash(self.last_hash, body)}
        path = self.directory / f"audit-{now:%Y-%m}.jsonl"
        # 줄바꿈을 '\n' 으로 고정한다(Windows 가 CRLF 로 바꾸지 않게). 쓰고 나서 디스크에 내린다.
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self.last_seq, self.last_hash = line["seq"], line["hash"]
        return line

    @staticmethod
    def anchor(line: dict[str, Any]) -> str:
        """Slack 결과 줄에 붙이는 PC 밖 고정점."""
        return f"#{line['seq']} {str(line['hash'])[:ANCHOR_CHARS]}"
