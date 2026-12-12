"""요청 파일(requests/<ID>.json), 받은편지함(inbox/), 중단 파일(KILL). 모두 %LOCALAPPDATA%\\margin-watch\\actions 아래.

요청의 '상태'는 여기 두지 않는다. 상태는 감사 로그가 기준이다(state_of).
"""

from __future__ import annotations

import json
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from ops_agent.actions.model import FINAL, REQUEST_ID, Request


def default_data_dir() -> Path:
    """%LOCALAPPDATA%\\margin-watch\\actions (Windows). 다른 OS 는 ~/.local/state/margin-watch/actions."""
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "margin-watch" / "actions"


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{secrets.token_hex(3)}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp, path)


class Store:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.requests = data_dir / "requests"
        self.inbox = data_dir / "inbox"
        self.kill_file = data_dir / "KILL"
        self.audit_dir = data_dir

    # 요청
    def save(self, request: Request, message: dict[str, str] | None = None) -> None:
        _write_json(self.requests / f"{request.id}.json", {"request": request.to_dict(), "message": message})

    def load(self, request_id: str) -> tuple[Request, dict[str, str] | None] | None:
        if not REQUEST_ID.fullmatch(request_id):
            return None
        path = self.requests / f"{request_id}.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        message = data.get("message") if isinstance(data.get("message"), dict) else None
        return Request.from_dict(data["request"]), message

    def ids(self) -> list[str]:
        return sorted(path.stem for path in self.requests.glob("*.json"))

    # 받은편지함: 응답기(제안)와 CLI(승인·거부·중단·재개)가 파일 하나씩 넣고, 실행기 한 스레드가 처리한 뒤 지운다
    def put(self, kind: str, payload: dict[str, Any], now: datetime) -> Path:
        path = self.inbox / f"{now:%Y%m%dT%H%M%S}-{secrets.token_hex(4)}-{kind}.json"
        _write_json(path, {"kind": kind, **payload})
        return path

    def take(self) -> list[tuple[Path, dict[str, Any] | None]]:
        """오래된 것부터. 읽지 못한 파일은 None(실행기가 버리고 기록한다)."""
        items: list[tuple[Path, dict[str, Any] | None]] = []
        for path in sorted(self.inbox.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                items.append((path, data if isinstance(data, dict) else None))
            except (OSError, json.JSONDecodeError):
                items.append((path, None))
        return items

    # 긴급 중단: 파일이 있으면 중단. 확인할 수 없으면 중단으로 본다(닫힌 쪽으로 실패)
    def kill_engaged(self) -> bool:
        try:
            return self.kill_file.exists()
        except OSError:
            return True

    def engage_kill(self, reason: str, actor: str, now: datetime) -> None:
        _write_json(self.kill_file, {"since": now.isoformat(), "actor": actor, "reason": reason[:200]})

    def release_kill(self) -> None:
        self.kill_file.unlink(missing_ok=True)


# 요청 상태를 바꾸지 않는 사건. approval_refused 는 승인자가 아닌 사람·다른 채널·다른 메시지의 클릭이다
# (기록은 남기고, 진짜 승인자는 그 뒤에도 승인·거부할 수 있다)
NON_STATE = frozenset({"proposal_received", "proposal_dropped", "approval_refused"})


def state_of(lines: list[dict[str, Any]], request_id: str) -> str | None:
    """감사 로그에서 그 요청의 마지막 상태. 상태를 바꾸지 않는 줄(제안 접수, 권한 없는 클릭)은 뺀다."""
    state = None
    for item in lines:
        if item.get("request_id") == request_id and item.get("event") not in NON_STATE:
            state = item.get("event")
    return state


def is_final(state: str | None) -> bool:
    return state in FINAL or state == "executing"
