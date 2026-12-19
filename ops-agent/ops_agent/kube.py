"""kubectl 을 부르는 유일한 곳.

이 패키지의 다른 모듈은 subprocess 를 부르지 않는다(tests/test_kube.py 가 확인한다).
읽기(run_kubectl)는 항상 context 와 읽기 전용 계정 흉내내기(--as)를 앞에 붙이고, 동사·플래그·자원·네임스페이스·--raw 경로는 허용 목록으로만 받는다.
쓰기(run_kubectl_operator, U5)는 따로 있다: 쓰기 계정, 고정 모양 2개, 실행기만 부른다(tests/test_actions_boundary.py).
클러스터 권한(deploy/helm/ops-agent-rbac)과는 별개인 코드 쪽 경계다.
"""

from __future__ import annotations

import json
import os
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

NAMESPACE = "margin-watch"  # 실데이터
REPLAY_NAMESPACE = "margin-watch-replay"  # 리플레이 연습 환경(U6, deploy/replay)
# 읽기 도구(MCP 3종)가 볼 네임스페이스. 프로세스가 시작할 때 환경변수에서 한 번 읽고, 도구 인자로는 바꿀 수 없다(모델이 못 고른다).
# 응답기의 리플레이 모드(--target replay)만 리플레이 값을 넘긴다. 없으면 실데이터.
TARGET_ENV = "MW_TARGET_NAMESPACE"
TARGET_NAMESPACES = (NAMESPACE, REPLAY_NAMESPACE)


def read_target(environ: dict[str, str] | None = None) -> str:
    """읽기 대상 네임스페이스. 허용 값 두 개 밖이면 시작하지 않는다."""
    value = (os.environ if environ is None else environ).get(TARGET_ENV, "") or NAMESPACE
    if value not in TARGET_NAMESPACES:
        raise ValueError(f"{TARGET_ENV} must be one of {list(TARGET_NAMESPACES)}")
    return value


READ_NAMESPACE = read_target()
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


def _check(args: Sequence[str], namespace: str | None = None) -> None:
    """허용한 모양만 통과한다. namespace 는 실행기(actions/facts.py)만 바꿔 부른다(tests/test_actions_boundary.py).

    get --raw <query_range 경로>
    get --raw <ALERTMANAGER_ALERTS 그대로>
    get <자원|events> [이름] -n <READ_NAMESPACE> -o json
    describe <자원> <이름> -n <READ_NAMESPACE>
    logs <파드> -n <READ_NAMESPACE> --tail=N --since=Ns [-c 컨테이너] [--previous] [--timestamps]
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
    namespace = READ_NAMESPACE if namespace is None else namespace
    _require(namespace in TARGET_NAMESPACES, "namespace is not allowed")
    _require(flags.get("-n") == namespace, f"only -n {namespace} is allowed")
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


def run_kubectl(args: Sequence[str], *, runner: Runner | None = None, namespace: str | None = None) -> str:
    """읽기 전용 kubectl 호출 한 번. 표준 출력(UTF-8)을 돌려준다."""
    _check(args, namespace)
    return _run([*BASE_ARGS, *args], runner)


# ---- 쓰기(U5): 사람이 승인한 요청만 실행기(ops_agent/actions/executor.py)가 부른다 ----
# 읽기 함수(run_kubectl)와 따로 둔다. 계정이 다르고(ops-agent-operator), 모양은 아래 둘뿐이다.
#   patch deployment <risk|collector> -n <구역> --type merge -p <파드 템플릿 주석 2개>   (재시작)
#   scale deployment/collector --replicas=<0|1> -n <구역>                              (멈춤·되살림)
# 구역(env)은 둘뿐이다: real = margin-watch, replay = 연습 구역 margin-watch-replay(2026-12-19 사용자 결정: 데모에서 승인한 조치가 연습 구역에서 실제로 실행된다).
# 구역마다 계정이 다르다. 연습 구역 계정은 margin-watch 에 아무 권한이 없어서(deploy/replay/manifests/operator-rbac.yaml),
# 코드가 네임스페이스를 잘못 만들어도 연습 요청이 실데이터를 바꾸지 못한다. env 에는 기본값을 두지 않는다(빠뜨리면 실데이터로 가지 않고 오류가 난다).
# 호출하는 쪽은 (조치, 대상, 요청 ID, 시각, dry_run, env) 만 넘기고 명령 문자열은 여기서만 만든다.
# 권한(deploy/helm/ops-agent-rbac/templates/operator.yaml)은 이름 지정 deployment 2개의 get·patch 와 collector scale 뿐이다.
OPERATOR_ACCOUNT = "system:serviceaccount:margin-watch:ops-agent-operator"
REPLAY_OPERATOR_ACCOUNT = "system:serviceaccount:margin-watch-replay:ops-agent-operator"
# 구역 -> (네임스페이스, 쓰기 계정)
OPERATOR_ENVS = {"real": (NAMESPACE, OPERATOR_ACCOUNT), "replay": (REPLAY_NAMESPACE, REPLAY_OPERATOR_ACCOUNT)}
RESTART_TARGETS = frozenset({"risk", "collector"})
SCALE_TARGETS = frozenset({"collector"})
SCALE_REPLICAS = {"stop": 0, "start": 1}
REQUEST_ANNOTATION = "margin-watch/action-request"
_REQUEST_ID = re.compile(r"[0-9a-f]{8}")


def operator_argv(
    action: str, target: str, request_id: str, *, restarted_at: str, dry_run: bool, env: str
) -> list[str]:
    """쓰기 명령 한 줄. 허용 모양이 아니면 KubectlError. restarted_at 은 UTC RFC 3339(초, Z)."""
    _require(env in OPERATOR_ENVS, "environment is not allowed")
    namespace, account = OPERATOR_ENVS[env]
    _require(_REQUEST_ID.fullmatch(request_id) is not None, "request id must be 8 lowercase hex characters")
    if action == "restart":
        _require(target in RESTART_TARGETS, "restart target is not allowed")
        _require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", restarted_at) is not None, "bad restart time")
        annotations = {"kubectl.kubernetes.io/restartedAt": restarted_at, REQUEST_ANNOTATION: request_id}
        body = json.dumps({"spec": {"template": {"metadata": {"annotations": annotations}}}}, separators=(",", ":"))
        args = ["patch", "deployment", target, "-n", namespace, "--type", "merge", "-p", body]
    elif action in SCALE_REPLICAS:
        _require(target in SCALE_TARGETS, "scale target is not allowed")
        args = ["scale", f"deployment/{target}", f"--replicas={SCALE_REPLICAS[action]}", "-n", namespace]
    else:
        raise KubectlError("action is not allowed")
    if dry_run:
        args.append("--dry-run=server")
    return ["kubectl", "--context", CONTEXT, f"--as={account}", "--request-timeout=20s", *args]


def run_kubectl_operator(
    action: str, target: str, request_id: str, *, restarted_at: str, dry_run: bool, env: str, runner: Runner | None = None
) -> str:
    """승인된 조치 한 번. dry_run 이면 서버가 권한·검증까지 하고 저장하지 않는다(--dry-run=server)."""
    return _run(operator_argv(action, target, request_id, restarted_at=restarted_at, dry_run=dry_run, env=env), runner)


def _run(argv: list[str], runner: Runner | None) -> str:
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
