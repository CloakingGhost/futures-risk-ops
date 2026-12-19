"""허용 조치 표, 알람-조치 대응표, 요청 모양.

허용 조치를 늘리려면 사용자 결정이 필요하다(CLAUDE.md, U5 계획 D3·D10). 주문 성격의 조치는 없다(절대 규칙 1).
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


@dataclass(frozen=True)
class ActionSpec:
    label: str  # Slack·CLI 에 보이는 이름(한국어)
    starts_collector: bool  # collector 를 새로 띄워 접근토큰을 받을 수 있는 조치(하루 상한)


# (조치, 대상) -> 설명. 롤백은 없다: 되돌리기는 사람이 revert PR(U3). risk 스케일·collector 2 이상도 없다.
ACTIONS: dict[tuple[str, str], ActionSpec] = {
    ("restart", "risk"): ActionSpec("risk 재시작", starts_collector=False),
    ("restart", "collector"): ActionSpec("collector 재시작", starts_collector=True),
    ("stop", "collector"): ActionSpec("collector 멈춤(레플리카 0)", starts_collector=False),
    ("start", "collector"): ActionSpec("collector 되살림(레플리카 1)", starts_collector=True),
}

# AI 가 알람마다 제안할 수 있는 조치(런북 ①⑥⑦ 의 조치 단계). 여기 없는 알람은 제안 없음.
# ① 의 되살림은 'collector 가 0대' 알람일 때만이다(2026-12-19 사용자 결정 A: AI 제안 → 사람 승인. 응답기가 라벨을 본다).
# ⑦ 은 collector 가 되풀이해 죽을 때만 멈춤이다(응답기가 라벨을 보고, 실행기 가드가 지금 울리는지 다시 본다).
ALERT_ACTIONS: dict[str, frozenset[tuple[str, str]]] = {
    "CollectorNoTradeInSession": frozenset({("restart", "collector"), ("start", "collector")}),
    "DbConnectionsHigh": frozenset({("restart", "risk")}),
    "PodRestartingRepeatedly": frozenset({("stop", "collector")}),
}

# 조치를 실행할 구역. real = 실데이터(margin-watch), replay = 연습 구역(margin-watch-replay, 2026-12-19 사용자 결정).
# 조치의 종류는 두 구역이 같다. 연습 구역 요청은 사람이 만든 것만 받는다(응답기는 연습 제안을 넘기지 않는다, U6).
ENVS = ("real", "replay")
REPLAY_MARK = "[연습용]"

WHY_MAX = 200
REQUEST_ID = re.compile(r"[0-9a-f]{8}")

# 끝 상태: 여기서 더 움직이지 않는다(한 번만)
FINAL = frozenset({"rejected", "expired", "denied", "cancelled", "executed", "executed_dry_run", "failed", "verified",
                   "verify_timeout"})
# 승인을 기다리는 상태
PENDING = frozenset({"requested", "posted"})


def canonical(value: Any) -> str:
    """해시에 쓰는 정규화 JSON. 쓰기와 검증이 이 함수 하나만 쓴다."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def new_request_id() -> str:
    return secrets.token_hex(4)


class ProposalError(ValueError):
    """제안이 허용 표·대응표 밖이거나 모양이 틀렸다."""


@dataclass(frozen=True)
class Request:
    id: str
    action: str
    target: str
    origin: str  # 'ai:<runs 키>' 또는 'cli:<사용자>'
    alerts: tuple[str, ...]
    drill: bool
    why: str
    created_at: str  # UTC
    expires_at: str  # UTC
    env: str = "real"

    @property
    def title(self) -> str:
        """Slack 에 보이는 조치 이름. 연습 구역 요청은 앞에 표시한다."""
        return f"{REPLAY_MARK} {self.spec.label}" if self.env == "replay" else self.spec.label

    @property
    def spec(self) -> ActionSpec:
        return ACTIONS[(self.action, self.target)]

    @property
    def hash(self) -> str:
        """요청 내용의 지문. 승인 줄에 넣고, 실행 직전에 다시 계산해 바뀌지 않았는지 본다."""
        return hashlib.sha256(canonical(self.to_dict()).encode("utf-8")).hexdigest()

    def expired(self, now: datetime) -> bool:
        return now >= parse_utc(self.expires_at)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["alerts"] = list(self.alerts)
        if self.env == "real":
            del data["env"]  # 이 칸이 생기기 전(2026-12-19)의 요청과 지문이 같아야 한다
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Request:
        request = cls(
            id=str(data["id"]),
            action=str(data["action"]),
            target=str(data["target"]),
            origin=str(data["origin"]),
            alerts=tuple(str(name) for name in data["alerts"]),
            drill=bool(data["drill"]),
            why=str(data["why"]),
            created_at=str(data["created_at"]),
            expires_at=str(data["expires_at"]),
            env=str(data.get("env", "real")),
        )
        validate(request)
        return request


def validate(request: Request) -> None:
    if not REQUEST_ID.fullmatch(request.id):
        raise ProposalError("request id must be 8 lowercase hex characters")
    if (request.action, request.target) not in ACTIONS:
        raise ProposalError(f"action not allowed: {request.action} {request.target}")
    if len(request.why) > WHY_MAX:
        raise ProposalError(f"why is longer than {WHY_MAX} characters")
    if not (request.origin.startswith("ai:") or request.origin.startswith("cli:")):
        raise ProposalError("origin must be ai:<run> or cli:<user>")
    if request.env not in ENVS:
        raise ProposalError("environment is not allowed")
    if request.env == "replay" and not request.origin.startswith("cli:"):
        raise ProposalError("replay requests come only from a person")
    parse_utc(request.created_at)
    parse_utc(request.expires_at)


def build_request(
    proposal: dict[str, Any], *, origin: str, now: datetime, expiry_seconds: int, request_id: str | None = None,
    env: str = "real",
) -> Request:
    """제안(응답기 inbox 파일 또는 CLI)을 요청으로. AI 제안은 알람-조치 대응표 안이어야 한다.

    env 는 제안 내용이 아니라 부르는 쪽이 정한다(service.py: 받은편지함 종류).
    """
    action, target = proposal.get("action"), proposal.get("target")
    if not isinstance(action, str) or not isinstance(target, str) or (action, target) not in ACTIONS:
        raise ProposalError(f"action not allowed: {action} {target}")
    alerts = proposal.get("alerts") or []
    if not isinstance(alerts, list) or not all(isinstance(name, str) for name in alerts):
        raise ProposalError("alerts must be a list of names")
    if origin.startswith("ai:"):
        allowed = set().union(*(ALERT_ACTIONS.get(name, frozenset()) for name in alerts)) if alerts else set()
        if (action, target) not in allowed:
            raise ProposalError(f"{action} {target} is not a runbook action for {','.join(alerts) or 'no alert'}")
    why = proposal.get("why") or ""
    if not isinstance(why, str):
        raise ProposalError("why must be text")
    request = Request(
        id=request_id or new_request_id(),
        action=action,
        target=target,
        origin=origin,
        alerts=tuple(alerts),
        drill=bool(proposal.get("drill", False)),
        why=" ".join(why.split())[:WHY_MAX],
        created_at=utc_text(now),
        expires_at=utc_text(now + timedelta(seconds=expiry_seconds)),
        env=env,
    )
    validate(request)
    return request
