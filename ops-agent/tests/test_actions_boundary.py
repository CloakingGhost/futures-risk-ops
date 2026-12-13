"""경계 시험(U5 계획 S3): 쓰기 kubectl 의 모양·계정, 쓰기 함수를 부르는 곳, 주문 성격 없음."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from ops_agent import kube
from ops_agent.actions.model import ACTIONS, ALERT_ACTIONS

PACKAGE = Path(kube.__file__).parent
ACTIONS_DIR = PACKAGE / "actions"
WHEN = "2026-12-12T02:00:00Z"


def test_restart_shape_is_a_fixed_patch_with_only_two_annotations():
    argv = kube.operator_argv("restart", "risk", "a1b2c3d4", restarted_at=WHEN, dry_run=False)
    assert argv[:5] == ["kubectl", "--context", "k3d-margin-watch",
                        "--as=system:serviceaccount:margin-watch:ops-agent-operator", "--request-timeout=20s"]
    assert argv[5:12] == ["patch", "deployment", "risk", "-n", "margin-watch", "--type", "merge"]
    body = json.loads(argv[13])
    assert body == {"spec": {"template": {"metadata": {"annotations": {
        "kubectl.kubernetes.io/restartedAt": WHEN, "margin-watch/action-request": "a1b2c3d4"}}}}}
    assert len(argv) == 14


@pytest.mark.parametrize(("action", "replicas"), [("stop", "0"), ("start", "1")])
def test_scale_shape_is_collector_zero_or_one(action, replicas):
    argv = kube.operator_argv(action, "collector", "a1b2c3d4", restarted_at=WHEN, dry_run=True)
    assert argv[5:] == ["scale", "deployment/collector", f"--replicas={replicas}", "-n", "margin-watch",
                        "--dry-run=server"]


@pytest.mark.parametrize(
    ("action", "target", "request_id"),
    [
        ("restart", "postgres", "a1b2c3d4"),
        ("restart", "pg-backup", "a1b2c3d4"),
        ("stop", "risk", "a1b2c3d4"),  # risk 스케일 없음
        ("scale", "collector", "a1b2c3d4"),
        ("delete", "collector", "a1b2c3d4"),
        ("rollback", "risk", "a1b2c3d4"),
        ("restart", "risk", "A1B2C3D4"),
        ("restart", "risk", "a1b2c3d4 --as=system:admin"),
        ("restart", "risk", "../../x"),
    ],
)
def test_anything_else_is_refused_before_kubectl(action, target, request_id):
    with pytest.raises(kube.KubectlError):
        kube.operator_argv(action, target, request_id, restarted_at=WHEN, dry_run=False)


def test_restart_time_is_checked_so_the_patch_body_cannot_be_injected():
    with pytest.raises(kube.KubectlError):
        kube.operator_argv("restart", "risk", "a1b2c3d4", restarted_at='x"}},"spec":{"replicas":5', dry_run=False)


def test_replicas_two_or_more_cannot_be_built():
    assert set(kube.SCALE_REPLICAS.values()) == {0, 1}


def test_read_path_never_uses_the_operator_account_and_still_refuses_writes():
    assert kube.OPERATOR_ACCOUNT not in " ".join(kube.BASE_ARGS)
    for verb in ("patch", "scale", "rollout"):
        with pytest.raises(kube.KubectlError):
            kube.run_kubectl([verb, "deployment", "risk", "-n", "margin-watch"])


def _imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
        if isinstance(node, ast.Attribute):
            names.add(node.attr)
        if isinstance(node, ast.Name):
            names.add(node.id)
    return names


def test_only_the_executor_reaches_the_write_function():
    users = sorted(
        path.relative_to(PACKAGE).as_posix()
        for path in PACKAGE.rglob("*.py")
        if path.name != "kube.py" and {"run_kubectl_operator", "operator_argv"} & _imports_of(path)
    )
    assert users == ["actions/executor.py"]


def test_the_actions_package_does_not_call_claude_or_the_responder_investigator():
    for path in ACTIONS_DIR.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "investigate" not in text, path.name
        assert not re.search(r"['\"]claude['\"]", text), path.name


def test_mcp_servers_and_the_responder_do_not_import_the_actions_package():
    """모델이 쓰는 MCP 서버와 응답기에서 실행기로 가는 길이 없다(PR-B 전까지는 응답기도)."""
    paths = [path for path in PACKAGE.glob("*.py")] + list((PACKAGE / "responder").glob("*.py"))
    for path in paths:
        assert "ops_agent.actions" not in path.read_text(encoding="utf-8"), path.name


def test_no_order_like_action_exists():
    """절대 규칙 1: 주문·정정·취소 성격의 조치가 없다."""
    names = {action for action, _ in ACTIONS} | {target for _, target in ACTIONS}
    names |= {action for pairs in ALERT_ACTIONS.values() for action, _ in pairs}
    assert names <= {"restart", "stop", "start", "risk", "collector"}
    for path in ACTIONS_DIR.glob("*.py"):
        text = path.read_text(encoding="utf-8").lower()
        assert not re.search(r"\border\b|주문하|/uapi/|tttc|vttc", text), path.name
