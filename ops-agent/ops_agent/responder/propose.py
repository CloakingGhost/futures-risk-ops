"""모델의 제안 조치를 거르고, 남은 것만 실행기 받은편지함에 파일로 넣는다(U5).

응답기는 실행기를 부르지 않는다. 실행기 패키지에서 쓰는 것은 대응표(actions.model)와 받은편지함 쓰기(actions.store)뿐이다
(tests/test_actions_boundary.py). 넣은 제안도 사람이 #approvals 에서 승인해야 실행되고, 실행기가 다시 거른다.

거르는 규칙:
- 'none' 이면 제안 없음.
- 가리킨 원인 후보 번호가 근거 대조에서 살아남은 후보여야 한다(근거 없는 제안은 버림).
- (조치, 대상)이 이번 알람들의 런북 조치(알람-조치 대응표) 안이어야 한다.
- collector 멈춤은 PodRestartingRepeatedly 가 collector 컨테이너로 울릴 때만.
- collector 가 시작하지 못하고 되풀이해 죽는 알람(reason=crashloop)이면 어떤 조치도 남기지 않는다. 모델이 고칠 설정을 짚었으면 재시작을 남기지 않는다. 사람이 설정을 고쳐야 한다.
- 시험 알람(job=drill)에서 나온 제안은 시험 요청(서버 dry-run)이 된다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ops_agent.actions.model import ACTIONS, ALERT_ACTIONS, new_request_id
from ops_agent.actions.store import Store
from ops_agent.responder.poll import Alert
from ops_agent.responder.schema import PROPOSALS
from ops_agent.responder.slack import escape
from ops_agent.responder.verify import Verified

REASON_KO = {
    "no_evidence": "근거 있는 원인 후보를 가리키지 않음",
    "not_runbook_action": "이 알람의 런북 조치가 아님",
    "not_collector_restarts": "collector 가 되풀이해 재시작하는 알람이 아님",
    "not_collector_down": "collector 가 0대라는 알람이 아님",
    "needs_fix": "설정이 원인이라 이 조치로 낫지 않음. 사람이 고쳐야 함",
    "disabled": "실행기 연결 안 됨",
}


@dataclass(frozen=True)
class Proposal:
    action: str = ""
    target: str = ""
    why: str = ""
    shown_number: int = 0  # Slack 보고에서 그 후보의 번호
    drill: bool = False
    dropped: str = ""  # 버린 이유(REASON_KO 키). 빈 값이면 남은 제안
    request_id: str = ""

    @property
    def none(self) -> bool:
        return not self.action and not self.dropped


def crash_loop(alert: Alert) -> bool:
    """① 의 '시작하지 못하고 되풀이해 죽는다' 규칙으로 울린 알람인가."""
    return alert.name == "CollectorNoTradeInSession" and alert.labels.get("reason") == "crashloop"


def decide(verified: Verified, alerts: tuple[Alert, ...]) -> Proposal:
    proposed = verified.report.proposed_action
    pair = PROPOSALS.get(proposed.action)
    if pair is None:
        return Proposal()
    action, target = pair
    if proposed.hypothesis not in verified.kept_numbers:
        return Proposal(action, target, dropped="no_evidence")
    # 설정이 원인이면 재시작은 같은 설정으로 다시 뜰 뿐이다. 멈춤은 런북 ⑦ 이 허용하므로 그대로 둔다(I1)
    if any(crash_loop(alert) for alert in alerts) or (action == "restart" and verified.report.manual_fix.setting):
        return Proposal(action, target, dropped="needs_fix")
    allowed = set().union(*(ALERT_ACTIONS.get(alert.name, frozenset()) for alert in alerts))
    if pair not in allowed or pair not in ACTIONS:
        return Proposal(action, target, dropped="not_runbook_action")
    if pair == ("stop", "collector") and not any(
        alert.name == "PodRestartingRepeatedly" and alert.labels.get("container") == "collector" for alert in alerts
    ):
        return Proposal(action, target, dropped="not_collector_restarts")
    if pair == ("start", "collector") and not any(
        alert.name == "CollectorNoTradeInSession" and alert.labels.get("deployment") == "collector" for alert in alerts
    ):
        return Proposal(action, target, dropped="not_collector_down")
    return Proposal(
        action,
        target,
        why=" ".join(proposed.why.split()),
        shown_number=verified.kept_numbers.index(proposed.hypothesis) + 1,
        drill=any(alert.drill for alert in alerts),
    )


def submit(proposal: Proposal, alerts: tuple[Alert, ...], store: Store | None, run_key: str, now: datetime) -> Proposal:
    """남은 제안을 받은편지함 파일로. 요청 ID 는 여기서 정해 보고에 적는다(실행기가 같은 ID 로 요청을 만든다)."""
    if not proposal.action or proposal.dropped:
        return proposal
    if store is None:
        return Proposal(proposal.action, proposal.target, dropped="disabled")
    request_id = new_request_id()
    store.put(
        "proposal",
        {
            "origin": f"ai:{run_key}",
            "proposed_at": now.isoformat(),
            "proposal": {
                "action": proposal.action,
                "target": proposal.target,
                "alerts": list(dict.fromkeys(alert.name for alert in alerts)),
                "why": proposal.why,
                "drill": proposal.drill,
                "request_id": request_id,
            },
        },
        now,
    )
    return Proposal(proposal.action, proposal.target, proposal.why, proposal.shown_number, proposal.drill,
                    request_id=request_id)


def line(proposal: Proposal) -> str:
    """보고의 '제안 조치' 줄. 실행은 사람이 #approvals 에서 승인할 때만이라는 것을 같이 적는다."""
    if proposal.none:
        return "*제안 조치* 없음"
    label = ACTIONS[(proposal.action, proposal.target)].label
    if proposal.dropped:
        return f"*제안 조치* 버림: {label}({REASON_KO.get(proposal.dropped, proposal.dropped)})"
    drill = " [시험: dry-run]" if proposal.drill else ""
    why = f" — {escape(proposal.why)}" if proposal.why else ""
    return (f"*제안 조치* {label}{drill} (근거: 후보 {proposal.shown_number}){why}\n"
            f"_#approvals 에서 사람이 승인해야 실행된다(요청 `{proposal.request_id}`, 10분). 승인 전에 런북을 먼저 본다._")
