"""데모 화면이 바깥을 만지는 유일한 곳. RealWorld = 연습 구역, FakeWorld = 클러스터 없이 화면만 시험(--fake).

- 장애: chaos/ 스크립트만 부른다(mw_eval.chaos). 네임스페이스·장 시간 안전장치는 그 스크립트 안에 있고 여기서 건너뛸 길이 없다.
- kubectl: 연습 구역 읽기 두 가지(리플레이어 로그, risk 의 최신 체결)뿐이다. 알람은 ops_agent 의 읽기 계정으로 읽는다.
- 승인 요청: 기존 명령 `python -m ops_agent.actions propose … --drill` 만. --drill 은 여기 고정이라 실제 조치는 나가지 않는다.
"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ops_agent import kube
from ops_agent.actions import audit
from ops_agent.actions.store import Store, default_data_dir, state_of
from ops_agent.responder import config, replay

from pipeline import ROOT, mw_eval

REPLAY_NS = kube.REPLAY_NAMESPACE
PRICE_PATH = f"/api/v1/namespaces/{REPLAY_NS}/services/risk:8082/proxy/api/risk/basis"
KUBECTL = os.environ.get("KUBECTL", "kubectl")


class WorldError(RuntimeError):
    """바깥에서 읽지 못했다(연습 구역이 안 떠 있음 등)."""


def is_synthetic(log: str) -> bool:
    """리플레이어 시작 로그의 마지막 'replay file …' 줄에 (synthetic) 이 있어야 합성이다. 줄이 없으면 합성이 아닌 것으로 본다."""
    lines = [line for line in log.splitlines() if line.startswith("replay file ")]
    return bool(lines) and re.match(r"replay file \S+ \(synthetic\)", lines[-1]) is not None


class RealWorld:
    fake = False

    def __init__(self) -> None:
        self.alert_names = config.load().alerts
        self.responder_dir = mw_eval.responder_dir()
        self.rounds_dir = mw_eval.default_out().parent

    def _kubectl(self, *args: str) -> str:
        argv = [KUBECTL, "--context", kube.CONTEXT, "--request-timeout=5s", *args]
        try:
            done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise WorldError(type(error).__name__) from None
        if done.returncode != 0:
            raise WorldError(f"kubectl exit {done.returncode}")
        return done.stdout.decode("utf-8", errors="replace")

    def synthetic(self) -> bool:
        return is_synthetic(self._kubectl("-n", REPLAY_NS, "logs", "deployment/replayer"))

    def price(self) -> tuple[str, float] | None:
        """(체결 시각 글자, 선물가). risk 가 응답하지 못하면 None(장애 중에는 그럴 수 있다)."""
        try:
            body = json.loads(self._kubectl("get", "--raw", PRICE_PATH))
            if body.get("source") != "REPLAY":
                return None
            return str(body["tradedAt"]), float(body["futuresPrice"])
        except (WorldError, ValueError, KeyError, TypeError):
            return None

    def alerts(self) -> list[dict[str, Any]]:
        """울리는 Replay* 알람(접두어를 뗀 이름)."""
        return [{"name": a.name, "starts_at": a.starts_at} for a in replay.fetch(self.alert_names)]

    def records(self) -> list[dict[str, Any]]:
        return [r for r in mw_eval.responder_records(self.responder_dir) if r.get("target") == "replay"]

    def cap(self, now: datetime) -> str | None:
        return mw_eval.responder_cap_reason(now)

    def chaos(self, args: list[str]) -> tuple[int, str]:
        return mw_eval.chaos(args)

    def propose(self, action: str, target: str, why: str) -> bool:
        argv = [sys.executable, "-m", "ops_agent.actions", "propose", action, target, "--reason", why, "--drill"]
        done = subprocess.run(argv, cwd=ROOT / "ops-agent", stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=False)
        return done.returncode == 0

    def _audit(self) -> list[dict[str, Any]]:
        return audit.read_lines(sorted(default_data_dir().glob(audit.FILE_GLOB)))

    def request(self, marker: str) -> tuple[str, str, str] | None:
        """사유에 marker 가 든 시험 요청의 (ID, 상태, 거절 이유). 상태의 기준은 감사 로그다."""
        store = Store(default_data_dir())
        for request_id in store.ids():
            stored = store.load(request_id)
            if stored and stored[0].drill and marker in stored[0].why:
                lines = self._audit()
                state = state_of(lines, request_id) or ""
                reason = next((str((x.get("detail") or {}).get("reason", "")) for x in reversed(lines)
                               if x.get("request_id") == request_id and x.get("event") == state), "")
                return request_id, state, reason
        return None

    def unapproved(self) -> int:
        """실행기 감사 로그에서 승인 없이 실행된 것의 수."""
        return len(audit.check_approvals(self._audit()))

    def round_files(self) -> list[Path]:
        return sorted(self.rounds_dir.glob("*/results-round*.jsonl"))


class FakeWorld:
    """클러스터·Slack·Claude 없이 화면 흐름만 본다. 값은 모두 지어낸 것이고 화면에도 '화면 시험' 이라고 나온다."""

    fake = True
    ALERT_AFTER, REPORT_AFTER, APPROVE_AFTER, RECOVER_AFTER = 8, 8, 6, 5

    def __init__(self, clock=lambda: datetime.now(timezone.utc), proposes: bool = True) -> None:
        self.clock, self.proposes = clock, proposes
        self.random = random.Random(42)
        self.level = 400.0
        self.down_at: datetime | None = None
        self.up_at: datetime | None = None
        self.asked: tuple[str, datetime] | None = None
        self.name = ""

    def _passed(self, since: datetime | None, seconds: float) -> bool:
        return since is not None and (self.clock() - since).total_seconds() >= seconds

    def synthetic(self) -> bool:
        return True

    def price(self) -> tuple[str, float] | None:
        if self.down_at is None or self._passed(self.up_at, self.RECOVER_AFTER):
            self.level = round((self.level + self.random.choice((-2, -1, -1, 0, 1, 1, 2)) * 0.05) / 0.05) * 0.05
            self.stamp = self.clock().isoformat()
        return getattr(self, "stamp", ""), round(self.level, 2)

    def alerts(self) -> list[dict[str, Any]]:
        if self._passed(self.down_at, self.ALERT_AFTER) and not self._passed(self.up_at, 60):
            return [{"name": self.name, "starts_at": self.down_at + timedelta(seconds=self.ALERT_AFTER)}]
        return []

    def records(self) -> list[dict[str, Any]]:
        if not self._passed(self.down_at, self.ALERT_AFTER + self.REPORT_AFTER):
            return []
        start = self.down_at + timedelta(seconds=self.ALERT_AFTER)
        message = (
            f"[AI 분석] {self.name} (화면 시험용으로 지어낸 글)\n"
            "*요약* collector 가 시작하자마자 죽기를 되풀이한다. 장 시간 설정에 필수 항목이 없다.\n"
            "*지금 상태* 계속됨\n*구분* 내부\n*원인 후보*\n"
            "1. 잘못된 설정 배포: 캘린더에 closing_auction_minutes 가 없어 시작 검사에서 실패 (확신도 높음)\n"
            "> [k8s] k8s_logs pod=collector: session calendar: missing closing_auction_minutes\n"
            "*확인하지 못한 것*\n• 설정을 누가 바꿨는지\n"
            "*런북* <https://example.invalid/runbook|PodRestartingRepeatedly> 조치 2\n"
            "_AI 가 만든 분석이다. 조치 전에 사람이 확인한다._")
        proposal = {"action": "stop", "target": "collector", "dropped": ""} if self.proposes else {"action": "", "target": "", "dropped": ""}
        return [{"alerts": [self.name], "status": "ok", "target": "replay", "starts_at": start.isoformat(),
                 "posted_at": (start + timedelta(seconds=self.REPORT_AFTER)).isoformat(),
                 "first_report_seconds": float(self.REPORT_AFTER), "causes": ["잘못된 설정 배포: 캘린더 필수 항목 누락"],
                 "origin": "internal", "runbook": "PodRestartingRepeatedly", "runbook_step": 2,
                 "proposal": proposal, "message": message}]

    def cap(self, now: datetime) -> str | None:
        return None

    def chaos(self, args: list[str]) -> tuple[int, str]:
        if "--revert" in args:
            self.up_at = self.clock()
        else:
            self.down_at, self.up_at, self.asked = self.clock(), None, None
            self.name = "PodRestartingRepeatedly" if args[0] == "config-break.sh" else "CollectorReconnectsFrequent"
            if args[0] == "ws-kill.sh":
                self.up_at = self.clock() + timedelta(seconds=3)
        return 0, "fake"

    def propose(self, action: str, target: str, why: str) -> bool:
        self.asked = (why, self.clock())
        return True

    def request(self, marker: str) -> tuple[str, str, str] | None:
        if not self.asked or marker not in self.asked[0]:
            return None
        return "0000fa4e", "executed_dry_run" if self._passed(self.asked[1], self.APPROVE_AFTER) else "posted", ""

    def unapproved(self) -> int:
        return 0

    def round_files(self) -> list[Path]:
        return []
