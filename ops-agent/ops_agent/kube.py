"""kubectl 을 부르는 유일한 곳.

이 패키지의 다른 모듈은 subprocess 를 부르지 않는다(tests/test_kube.py 가 확인한다).
항상 context 와 읽기 전용 계정 흉내내기(--as)를 앞에 붙이고, 동사·플래그·자원·네임스페이스·--raw 경로는 허용 목록으로만 받는다.
클러스터 권한(deploy/helm/ops-agent-rbac)과는 별개인 코드 쪽 경계다.
"""

from __future__ import annotations

import re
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
# 응답기(responder/poll.py)만 쓰는 Alertmanager 알람 목록. 쿼리까지 고정된 이 문자열 하나만 통과한다.
# MCP 도구는 이 경로를 만들지 않는다(tests/test_responder_boundary.py 가 확인한다).
ALERTMANAGER_ALERTS = (
    "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-alertmanager:9093/proxy"
    "/api/v2/alerts?active=true&silenced=false&inhibited=false"
)

NAMESPACE = "margin-watch"
# get·describe 로 볼 수 있는 자원. secrets·configmaps 는 없다
RESOURCES = frozenset(
    {"pods", "deployments", "statefulsets", "replicasets", "jobs", "cronjobs", "services", "persistentvolumeclaims"}
)
# 자원·파드·컨테이너 이름. '-' 로 시작할 수 없어 플래그로 읽히지 않고, '/'·','·공백이 없어 다른 자원을 가리킬 수 없다
NAME_PATTERN = r"[a-z0-9]([-a-z0-9.]{0,61}[a-z0-9])?"
_NAME = re.compile(NAME_PATTERN)

ALLOWED_VERBS = frozenset({"get", "describe", "logs"})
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


def _split(args: Sequence[str]) -> tuple[list[str], dict[str, str]]:
    """동사 뒤의 인자를 위치 인자와 플래그로 나눈다. 아는 모양이 아니면 거절한다."""
    positionals: list[str] = []
    flags: dict[str, str] = {}
    rest = iter(args)
    for arg in rest:
        if arg in ("-n", "-c", "-o"):
            name, value = arg, next(rest, "")
        elif arg.startswith(("--tail=", "--since=")):
            name, _, value = arg.partition("=")
        elif arg in ("--previous", "--timestamps"):
            name, value = arg, ""
        elif arg.startswith("-"):
            raise KubectlError("kubectl flag is not allowed")
        else:
            positionals.append(arg)
            continue
        if name in flags:
            raise KubectlError("kubectl flag is repeated")
        flags[name] = value
    return positionals, flags


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise KubectlError(message)


def _check(args: Sequence[str]) -> None:
    """허용한 모양만 통과한다.

    get --raw <query_range 경로>
    get --raw <ALERTMANAGER_ALERTS 그대로>
    get <자원|events> [이름] -n margin-watch -o json
    describe <자원> <이름> -n margin-watch
    logs <파드> -n margin-watch --tail=N --since=Ns [-c 컨테이너] [--previous] [--timestamps]
    """
    _require(bool(args) and args[0] in ALLOWED_VERBS, "kubectl verb is not allowed")
    verb = args[0]
    if len(args) > 1 and args[1] == "--raw":
        _require(verb == "get" and len(args) == 3, "--raw must be called as: get --raw <path>")
        _require(
            args[2] == ALERTMANAGER_ALERTS or args[2].split("?", 1)[0] in ALLOWED_RAW_PATHS, "--raw path is not allowed"
        )
        return
    positionals, flags = _split(args[1:])
    _require(flags.get("-n") == NAMESPACE, f"only -n {NAMESPACE} is allowed")
    if verb == "get":
        _require(set(flags) == {"-n", "-o"} and flags["-o"] == "json", "get takes only -n and -o json")
        _require(len(positionals) in (1, 2) and positionals[0] in RESOURCES | {"events"}, "resource is not allowed")
        names = positionals[1:]
    elif verb == "describe":
        _require(set(flags) == {"-n"}, "describe takes only -n")
        _require(len(positionals) == 2 and positionals[0] in RESOURCES, "resource is not allowed")
        names = positionals[1:]
    else:
        _require(set(flags) <= {"-n", "-c", "--tail", "--since", "--previous", "--timestamps"}, "flag is not allowed")
        _require(re.fullmatch(r"[1-9]\d?|1\d\d|200", flags.get("--tail", "")) is not None, "logs needs --tail 1..200")
        _require(re.fullmatch(r"[1-9]\d{0,4}s", flags.get("--since", "")) is not None, "logs needs --since in seconds")
        _require(len(positionals) == 1, "logs takes one pod name")
        names = positionals + ([flags["-c"]] if "-c" in flags else [])
    _require(all(_NAME.fullmatch(name) for name in names), "name is not a valid kubernetes name")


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
