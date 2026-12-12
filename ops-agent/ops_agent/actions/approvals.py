"""승인 레코드(Grant). 실행 함수(executor.Executor.execute)는 이것 없이는 부를 수 없다(카드 Day 15 L112).

Grant 는 이 모듈의 grant() 만 만든다. 그것도 감사 로그에 이미 쓴 'approved' 줄이 있어야 만든다.
실행기는 받은 Grant 를 믿지 않고 실행 직전에 감사 로그 파일에서 그 줄을 다시 찾는다(이중 확인).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ops_agent.actions.model import Request

_KEY = object()  # 모듈 밖에서는 Grant 를 만들 수 없게 하는 표식


class GrantError(RuntimeError):
    """승인 레코드를 만들 수 없다."""


@dataclass(frozen=True)
class Grant:
    request: Request
    approval_seq: int
    approval_hash: str
    actor: str
    _key: object = field(repr=False, compare=False, default=None)

    def __post_init__(self) -> None:
        if self._key is not _KEY:
            raise TypeError("Grant can only be created by approvals.grant()")


def grant(request: Request, approved_line: dict[str, Any]) -> Grant:
    """감사 로그에 쓴 approved 줄로 승인 레코드를 만든다. 줄이 이 요청의 승인이 아니면 GrantError."""
    detail = approved_line.get("detail") if isinstance(approved_line.get("detail"), dict) else {}
    if (
        approved_line.get("event") != "approved"
        or approved_line.get("request_id") != request.id
        or detail.get("request_hash") != request.hash
        or not isinstance(approved_line.get("seq"), int)
        or not isinstance(approved_line.get("hash"), str)
    ):
        raise GrantError("the audit line is not the approval of this request")
    return Grant(
        request=request,
        approval_seq=approved_line["seq"],
        approval_hash=approved_line["hash"],
        actor=str(approved_line.get("actor")),
        _key=_KEY,
    )
