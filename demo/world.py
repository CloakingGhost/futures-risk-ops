"""데모 화면이 바깥을 만지는 유일한 곳. RealWorld = 연습 구역, FakeWorld = 클러스터 없이 화면만 시험(--fake).

- 장애: chaos/ 스크립트만 부른다(mw_eval.chaos). 네임스페이스·장 시간 안전장치는 그 스크립트 안에 있고 여기서 건너뛸 길이 없다.
- kubectl: 연습 구역 읽기 세 가지(리플레이어 로그, risk 의 최신 체결, 수집기 대수)뿐이다. 알람은 ops_agent 의 읽기 계정으로 읽는다.
- 승인 요청: 기존 명령 `python -m ops_agent.actions propose … --replay` 만. --replay 는 여기 고정이라 승인해도 연습 구역에서만 실행된다.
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

    def replicas(self) -> tuple[int, int] | None:
        """연습 구역 수집기의 (준비된 대수, 목표 대수). 못 읽으면 None."""
        try:
            body = json.loads(self._kubectl("-n", REPLAY_NS, "get", "deployment", "collector", "-o", "json"))
            return int(body["status"].get("readyReplicas", 0)), int(body["spec"]["replicas"])
        except (WorldError, ValueError, KeyError, TypeError):
            return None

    def alerts(self) -> list[dict[str, Any]]:
        """울리는 Replay* 알람(접두어를 뗀 이름)."""
        return [{"name": a.name, "starts_at": a.starts_at} for a in replay.fetch(self.alert_names)]

    def records(self) -> list[dict[str, Any]]:
        return [r for r in mw_eval.responder_records(self.responder_dir) if r.get("target") == "replay"]

    def closings(self) -> list[dict[str, Any]]:
        """응답기가 올린 종료 보고(closed-*.jsonl)."""
        out = []
        for path in sorted(self.responder_dir.glob("closed-*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    item = json.loads(line)
                except ValueError:  # 쓰는 중인 줄. 다음에 다시
                    continue
                if item.get("target") == "replay":
                    out.append(item)
        return out

    def cap(self, now: datetime) -> str | None:
        return mw_eval.responder_cap_reason(now)

    def chaos(self, args: list[str]) -> tuple[int, str]:
        return mw_eval.chaos(args)

    def propose(self, action: str, target: str, why: str, drill: bool) -> bool:
        argv = [sys.executable, "-m", "ops_agent.actions", "propose", action, target, "--reason", why, "--replay",
                *(["--drill"] if drill else [])]
        done = subprocess.run(argv, cwd=ROOT / "ops-agent", stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=False)
        return done.returncode == 0

    def _audit(self) -> list[dict[str, Any]]:
        return audit.read_lines(sorted(default_data_dir().glob(audit.FILE_GLOB)))

    def request(self, marker: str) -> tuple[str, str, str, datetime | None] | None:
        """사유에 marker 가 든 연습 구역 요청의 (ID, 상태, 거절 이유, 승인 시각). 상태의 기준은 감사 로그다."""
        store = Store(default_data_dir())
        for request_id in store.ids():
            stored = store.load(request_id)
            if stored and stored[0].env == "replay" and f"[데모 {marker}]" in stored[0].why:
                lines = self._audit()
                state = state_of(lines, request_id) or ""
                reason = next((str((x.get("detail") or {}).get("reason", "")) for x in reversed(lines)
                               if x.get("request_id") == request_id and x.get("event") == state), "")
                approved = next((x["ts"] for x in lines if x.get("request_id") == request_id and x.get("event") == "approved"), None)
                return request_id, state, reason, mw_eval.parse_time(approved)
        return None

    def unapproved(self) -> int:
        """실행기 감사 로그에서 승인 없이 실행된 것의 수."""
        return len(audit.check_approvals(self._audit()))

    def round_files(self) -> list[Path]:
        return sorted(self.rounds_dir.glob("*/results-round*.jsonl"))


class FakeWorld:
    """클러스터·Slack·Claude 없이 화면 흐름만 본다. 값은 모두 지어낸 것이고 화면에도 '화면 시험' 이라고 나온다."""

    fake = True
    ALERT_AFTER, REPORT_AFTER, APPROVE_AFTER, RECOVER_AFTER, CLOSE_AFTER = 8, 8, 6, 5, 12
    FIX_AFTER = 12  # 사람이 보고를 읽고 설정을 고치는 데 걸린 것으로 치는 시간
    # 장애 -> (알람, 원인, 제안, 런북 조치 번호)
    STORY = {
        "env-break.sh": ("CollectorNoTradeInSession", "SPRING_DATASOURCE_URL 의 DB 호스트 이름이 잘못돼 시작하다 죽는다", "", 5),
        "collector-stop.sh": ("CollectorNoTradeInSession", "collector 레플리카가 0 이라 파드가 없다", "start", 4),
        "config-break.sh": ("PodRestartingRepeatedly", "잘못된 설정 배포: 캘린더에 closing_auction_minutes 가 없어 시작 검사에서 실패", "stop", 2),
        "disk-fill.sh": ("NodeDiskUsageHigh", "큰 임시 파일이 노드 디스크를 채웠다", "", 1),
        "ws-kill.sh": ("CollectorReconnectsFrequent", "시세 서버와의 연결이 짧게 여러 번 끊겼다", "", 2),
    }

    def __init__(self, clock=lambda: datetime.now(timezone.utc), proposes: bool = True) -> None:
        self.clock, self.proposes = clock, proposes
        self.random = random.Random(42)
        self.level = 400.0
        self.script = ""
        self.down_at: datetime | None = None
        self.up_at: datetime | None = None
        self.asked: tuple[str, datetime, bool] | None = None

    def _passed(self, since: datetime | None, seconds: float) -> bool:
        return since is not None and (self.clock() - since).total_seconds() >= seconds

    def _approved(self) -> bool:
        done = self.asked is not None and self._passed(self.asked[1], self.APPROVE_AFTER)
        if done and not self.asked[2] and self.up_at is None:  # 진짜 실행이면 그때부터 되살아난다
            self.up_at = self.asked[1] + timedelta(seconds=self.APPROVE_AFTER)
        return done

    def synthetic(self) -> bool:
        return True

    def price(self) -> tuple[str, float] | None:
        self._approved()
        if self.down_at is None or self.script == "disk-fill.sh" or self._passed(self.up_at, self.RECOVER_AFTER):
            self.level = round((self.level + self.random.choice((-2, -1, -1, 0, 1, 1, 2)) * 0.05) / 0.05) * 0.05
            self.stamp = self.clock().isoformat()
        return getattr(self, "stamp", ""), round(self.level, 2)

    def replicas(self) -> tuple[int, int] | None:
        self._approved()
        down = self.down_at is not None and self.script in ("collector-stop.sh", "config-break.sh", "env-break.sh")
        if not down or self._passed(self.up_at, self.RECOVER_AFTER):
            return 1, 1
        return 0, 0 if self.script == "collector-stop.sh" and self.up_at is None else 1

    def alerts(self) -> list[dict[str, Any]]:
        # 재시작·재접속 알람은 창(30분)이 지나야 꺼진다. 화면 시험에서는 60초로 줄인다
        lasts = 60 if self.script in ("config-break.sh", "ws-kill.sh") else self.RECOVER_AFTER + 3
        if self._passed(self.down_at, self.ALERT_AFTER) and not self._passed(self.up_at, lasts):
            return [{"name": self.STORY[self.script][0], "starts_at": self._alert_at()}]
        return []

    def _alert_at(self) -> datetime:
        return self.down_at + timedelta(seconds=self.ALERT_AFTER)

    def records(self) -> list[dict[str, Any]]:
        if not self._passed(self.down_at, self.ALERT_AFTER + self.REPORT_AFTER):
            return []
        name, cause, action, step = self.STORY[self.script]
        start = self._alert_at()
        message = (
            f"[AI 분석] {name} (화면 시험용으로 지어낸 글)\n*요약* {cause}.\n*지금 상태* 계속됨\n*구분* 내부\n*원인 후보*\n"
            f"1. {cause} (확신도 높음)\n> [k8s] 지어낸 근거 한 줄\n*확인하지 못한 것*\n• 누가 바꿨는지\n"
            f"*런북* <https://example.invalid/runbook|{name}> 조치 {step}\n_AI 가 만든 분석이다. 조치 전에 사람이 확인한다._")
        fix = {"setting": "", "fix": ""}
        if self.script == "env-break.sh" and self.proposes:
            fix = {"setting": "SPRING_DATASOURCE_URL", "fix": "DB 호스트 이름이 postgress 로 적혀 있다. 실제 DB 서비스 이름을 확인해 고친다(지어낸 글)"}
            message = message.replace("*런북*", f"*사람이 고칠 것* {fix['setting']}: {fix['fix']}\n*런북*")
        proposal = {"action": action, "target": "collector" if action else "", "dropped": ""} if self.proposes else {"action": "", "target": "", "dropped": ""}
        return [{"alerts": [name], "status": "ok", "target": "replay", "starts_at": start.isoformat(),
                 "posted_at": (start + timedelta(seconds=self.REPORT_AFTER)).isoformat(),
                 "first_report_seconds": float(self.REPORT_AFTER), "causes": [cause],
                 "origin": "external" if self.script == "ws-kill.sh" else "internal", "runbook": name, "runbook_step": step,
                 "proposal": proposal, "manual_fix": fix, "message": message}]

    def closings(self) -> list[dict[str, Any]]:
        if not self.up_at or not self.records() or self.alerts() or not self._passed(self.up_at, self.RECOVER_AFTER + self.CLOSE_AFTER):
            return []
        name, cause, *_ = self.STORY[self.script]
        message = (f"[종료 보고] {name} (화면 시험용으로 지어낸 글)\n*결과* 알람이 모두 풀렸다.\n*시간 순서*\n• 알람이 울림\n• AI 첫 보고\n"
                   f"• 알람이 풀림\n*AI 가 본 원인(1순위)* {cause}\n*사람이 채울 것* 확정 원인, 영향, 재발 방지")
        return [{"alerts": [name], "target": "replay", "starts_at": self._alert_at().isoformat(),
                 "posted_at": self.clock().isoformat(), "message": message}]

    def cap(self, now: datetime) -> str | None:
        return None

    def chaos(self, args: list[str]) -> tuple[int, str]:
        if "--revert" in args:
            self.up_at = self.clock()
        else:
            self.script, self.down_at, self.up_at, self.asked = args[0], self.clock(), None, None
            if self.script == "ws-kill.sh":
                self.up_at = self.clock() + timedelta(seconds=3)
            if self.script == "env-break.sh":
                self.up_at = self.clock() + timedelta(seconds=self.ALERT_AFTER + self.REPORT_AFTER + self.FIX_AFTER)
        return 0, "fake"

    def propose(self, action: str, target: str, why: str, drill: bool) -> bool:
        self.asked = (why, self.clock(), drill)
        return True

    def request(self, marker: str) -> tuple[str, str, str, datetime | None] | None:
        if not self.asked or marker not in self.asked[0]:
            return None
        if not self._approved():
            return "0000fa4e", "posted", "", None
        return "0000fa4e", "executed_dry_run" if self.asked[2] else "verified", "", self.asked[1] + timedelta(seconds=self.APPROVE_AFTER)

    def unapproved(self) -> int:
        return 0

    def round_files(self) -> list[Path]:
        return []
