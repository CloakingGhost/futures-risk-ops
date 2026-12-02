"""kubectl 을 부르는 유일한 곳.

이 패키지의 다른 모듈은 subprocess 를 부르지 않는다(tests/test_kube.py 가 확인한다).
항상 context 와 읽기 전용 계정 흉내내기(--as)를 앞에 붙이고, 동사·플래그·--raw 경로는 허용 목록으로만 받는다.
클러스터 권한(deploy/helm/ops-agent-rbac)과는 별개인 코드 쪽 경계다.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence

from ops_agent.redact import redact

CONTEXT = "k3d-margin-watch"
SERVICE_ACCOUNT = "system:serviceaccount:margin-watch:ops-agent-reader"
BASE_ARGS: tuple[str, ...] = (
    "kubectl",
    "--context",
    CONTEXT,
    f"--as={SERVICE_ACCOUNT}",
    "--request-timeout=20s",
)
TIMEOUT_SECONDS = 30

PROMETHEUS_QUERY_RANGE = (
    "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy/api/v1/query_range"
)
LOKI_QUERY_RANGE = "/api/v1/namespaces/monitoring/services/loki:3100/proxy/loki/api/v1/query_range"

ALLOWED_VERBS = frozenset({"get"})
ALLOWED_FLAGS = frozenset({"--raw"})
ALLOWED_RAW_PATHS = frozenset({PROMETHEUS_QUERY_RANGE, LOKI_QUERY_RANGE})

# (인자 목록, 제한 시간) -> (종료 코드, 표준 출력, 표준 오류). 시험은 가짜를 넣는다.
Runner = Callable[[list[str], float], tuple[int, bytes, bytes]]


class KubectlError(RuntimeError):
    """kubectl 호출이 실패했거나 허용되지 않은 호출을 만들려 했다."""


def _subprocess_runner(argv: list[str], timeout: float) -> tuple[int, bytes, bytes]:
    # stdin 을 닫는다. MCP stdio 서버의 stdin 은 통신선이라 자식이 물려받으면 안 된다.
    done = subprocess.run(
        argv,
        shell=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    return done.returncode, done.stdout, done.stderr


def _check(args: Sequence[str]) -> None:
    if not args or args[0] not in ALLOWED_VERBS:
        raise KubectlError("kubectl verb is not allowed")
    for arg in args[1:]:
        if arg.startswith("-") and arg.split("=", 1)[0] not in ALLOWED_FLAGS:
            raise KubectlError("kubectl flag is not allowed")
    if any(arg.split("=", 1)[0] == "--raw" for arg in args):
        if len(args) != 3 or args[1] != "--raw":
            raise KubectlError("--raw must be called as: get --raw <path>")
        if args[2].split("?", 1)[0] not in ALLOWED_RAW_PATHS:
            raise KubectlError("--raw path is not allowed")


def run_kubectl(args: Sequence[str], *, runner: Runner | None = None) -> str:
    """읽기 전용 kubectl 호출 한 번. 표준 출력(UTF-8)을 돌려준다."""
    _check(args)
    argv = [*BASE_ARGS, *args]
    try:
        code, out, err = (runner or _subprocess_runner)(argv, TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise KubectlError(f"kubectl timed out after {TIMEOUT_SECONDS}s (is Docker running?)") from None
    except FileNotFoundError:
        raise KubectlError("kubectl is not in PATH") from None
    if code != 0:
        message = redact(err.decode("utf-8", errors="replace").strip())[:300]
        raise KubectlError(f"kubectl failed (exit {code}): {message}")
    return out.decode("utf-8", errors="replace")
