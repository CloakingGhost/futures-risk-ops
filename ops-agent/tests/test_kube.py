"""kubectl 호출 경계: 항상 흉내내기, 읽기 동사만, 허용한 --raw 경로만, subprocess 는 한 파일."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from ops_agent import kube

PACKAGE = Path(kube.__file__).parent
RAW = f"{kube.PROMETHEUS_QUERY_RANGE}?query=up"


class Recorder:
    def __init__(self, code: int = 0, out: bytes = b"ok", err: bytes = b"") -> None:
        self.calls: list[list[str]] = []
        self.result = (code, out, err)

    def __call__(self, argv: list[str], timeout: float) -> tuple[int, bytes, bytes]:
        self.calls.append(argv)
        return self.result


def test_every_call_impersonates_the_reader_account_on_the_local_cluster():
    run = Recorder()
    assert kube.run_kubectl(["get", "--raw", RAW], runner=run) == "ok"
    argv = run.calls[0]
    assert argv[0] == "kubectl"
    assert argv[1:3] == ["--context", "k3d-margin-watch"]
    assert "--as=system:serviceaccount:margin-watch:ops-agent-reader" in argv
    assert argv[-3:] == ["get", "--raw", RAW]


@pytest.mark.parametrize(
    "verb",
    ["delete", "apply", "create", "patch", "replace", "edit", "exec", "scale", "rollout", "port-forward", "cp",
     "attach", "drain", "cordon", "label", "annotate", "proxy", "auth", "config", "run"],
)
def test_write_and_unknown_verbs_are_refused_before_kubectl_runs(verb):
    run = Recorder()
    with pytest.raises(kube.KubectlError):
        kube.run_kubectl([verb, "pods"], runner=run)
    assert run.calls == []


@pytest.mark.parametrize(
    "flag",
    ["--as=system:admin", "--as-group=system:masters", "--context=other", "--kubeconfig=x", "--server=http://x",
     "-s", "--token=x", "--user=admin", "--cluster=x", "-A", "--all-namespaces", "-f", "--force"],
)
def test_flags_that_could_change_identity_or_scope_are_refused(flag):
    run = Recorder()
    with pytest.raises(kube.KubectlError):
        kube.run_kubectl(["get", "pods", flag], runner=run)
    assert run.calls == []


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/namespaces/margin-watch/secrets",
        "/api/v1/secrets",
        "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-grafana:80/proxy/api/dashboards",
        "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy/api/v1/admin/tsdb/delete_series",
        kube.PROMETHEUS_QUERY_RANGE + "/../../../../secrets",
    ],
)
def test_only_the_query_range_path_can_be_read_raw(path):
    run = Recorder()
    with pytest.raises(kube.KubectlError):
        kube.run_kubectl(["get", "--raw", path], runner=run)
    assert run.calls == []


def test_raw_cannot_be_combined_with_other_arguments():
    run = Recorder()
    for args in (["get", "pods", "--raw", RAW], ["get", f"--raw={RAW}"], ["get", "--raw", RAW, "pods"]):
        with pytest.raises(kube.KubectlError):
            kube.run_kubectl(args, runner=run)
    assert run.calls == []


def test_error_message_is_masked_and_short():
    run = Recorder(code=1, err=("boom token=FAKEFAKE " + "x " * 500).encode())
    with pytest.raises(kube.KubectlError) as raised:
        kube.run_kubectl(["get", "--raw", RAW], runner=run)
    assert "FAKEFAKE" not in str(raised.value)
    assert len(str(raised.value)) < 400


def test_timeout_and_missing_binary_become_kubectl_errors():
    def slow(argv, timeout):
        raise subprocess.TimeoutExpired(argv, timeout)

    def missing(argv, timeout):
        raise FileNotFoundError(argv[0])

    for runner in (slow, missing):
        with pytest.raises(kube.KubectlError):
            kube.run_kubectl(["get", "--raw", RAW], runner=runner)


def test_real_runner_uses_no_shell_and_closes_stdin(monkeypatch):
    seen = {}

    def fake_run(argv, **kwargs):
        seen.update(kwargs, argv=argv)
        return subprocess.CompletedProcess(argv, 0, b"ok", b"")

    monkeypatch.setattr(kube.subprocess, "run", fake_run)
    kube.run_kubectl(["get", "--raw", RAW])
    assert seen["shell"] is False
    assert seen["stdin"] == subprocess.DEVNULL
    assert seen["timeout"] == 30


def test_no_other_module_starts_processes():
    # kubectl 은 kube.py, claude -p 는 응답기의 investigate.py 만 띄운다(investigate.py 는 kubectl 을 부르지 않는다:
    # tests/test_responder_boundary.py). MCP 서버 모듈은 프로세스를 띄우지 않는다.
    forbidden = re.compile(r"\bsubprocess\b|\bos\.(system|popen|exec\w*|spawn\w*)\b|\bPopen\b|create_subprocess")
    users = sorted(
        path.relative_to(PACKAGE).as_posix()
        for path in PACKAGE.rglob("*.py")
        if forbidden.search(path.read_text(encoding="utf-8"))
    )
    assert users == ["kube.py", "responder/investigate.py"]


# ===== U6: 읽기 대상 네임스페이스(MW_TARGET_NAMESPACE) =====


@pytest.mark.parametrize(
    ("environ", "expected"),
    [({}, "margin-watch"), ({"MW_TARGET_NAMESPACE": ""}, "margin-watch"),
     ({"MW_TARGET_NAMESPACE": "margin-watch"}, "margin-watch"),
     ({"MW_TARGET_NAMESPACE": "margin-watch-replay"}, "margin-watch-replay")],
)
def test_read_target_takes_only_two_values(environ, expected):
    assert kube.read_target(environ) == expected


@pytest.mark.parametrize("value", ["monitoring", "kube-system", "default", "margin-watch ", "MARGIN-WATCH", "argocd"])
def test_read_target_refuses_other_namespaces(value):
    with pytest.raises(ValueError):
        kube.read_target({"MW_TARGET_NAMESPACE": value})


def test_replay_target_moves_reads_but_never_writes(monkeypatch):
    monkeypatch.setattr(kube, "READ_NAMESPACE", kube.REPLAY_NAMESPACE)
    with pytest.raises(kube.KubectlError):
        kube._check(["get", "pods", "-n", "margin-watch", "-o", "json"])
    kube._check(["get", "pods", "-n", "margin-watch-replay", "-o", "json"])
    # 쓰기(실행기)의 네임스페이스는 읽기 대상이 아니라 요청의 구역이 정한다(test_actions_boundary.py)
    assert kube.NAMESPACE == "margin-watch"
