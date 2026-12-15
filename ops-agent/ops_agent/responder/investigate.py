"""claude -p 실행기. 이 패키지에서 kube.py 말고 프로세스를 띄우는 유일한 파일이다(kubectl 은 부르지 않는다).

호출 모양(2026-12-05 S1 에서 Claude Code 2.1.336 으로 확인):
- 구독 로그인으로 돈다(--bare 를 쓰지 않는다. --bare 는 API 키만 읽는다). --restricted 로도 구독 로그인을 읽었다(apiKeySource none).
- --tools "" + --strict-mcp-config + --mcp-config: system/init 의 도구가 MCP 7개와 StructuredOutput(--json-schema 가 쓰는 내부 도구)뿐.
- --restricted: 사용자·프로젝트·로컬 설정 파일(훅 포함)을 읽지 않는다. 세션마다 --settings 로 붙는 마스터 경보 훅도 없다.
- --no-session-persistence: 세션 기록이 남지 않는다. 작업 폴더는 빈 폴더(CLAUDE.md 를 읽지 않게).
- 구조화 출력은 마지막 result 이벤트의 structured_output. num_turns·duration_ms·usage 도 거기 있다.
- 한도는 rate_limit_event(rate_limit_info.status)로 알린다. 한도 초과·로그인 풀림 때의 정확한 모양은 확인하지 못했다(가정, 아래 classify).
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ops_agent.redact import redact
from ops_agent.responder.config import OPS_AGENT_DIR
from ops_agent.responder.schema import TOOL_IDS, Report
from ops_agent.responder.verify import ToolCall

SERVER_MODULES = {
    "mw-prometheus": "ops_agent.prometheus_server",
    "mw-loki": "ops_agent.loki_server",
    "mw-k8s": "ops_agent.k8s_server",
}
STRUCTURED_OUTPUT_TOOL = "StructuredOutput"
# 자식 프로세스(claude, MCP 서버)에 넘기지 않는 환경변수
SECRET_VARS = frozenset({"SLACK_AI_WEBHOOK", "SLACK_REPLAY_WEBHOOK"})
DROP_PREFIXES = ("ANTHROPIC_",)  # API 키가 있으면 구독 대신 API 과금으로 돌 수 있다
# Claude Code 세션 안에서 응답기를 켰을 때 그 세션에 섞이지 않게 지운다(예약 작업에는 없는 값)
SESSION_VARS = frozenset(
    {
        "CLAUDE_CODE_SESSION_ID",
        "CLAUDE_CODE_CHILD_SESSION",
        "CLAUDE_CODE_MESSAGING_SOCKET",
        "CLAUDE_CODE_MESSAGING_TOKEN",
        "CLAUDE_CODE_CHILD_NOTES_DIR",
        "CLAUDE_CODE_SESSION_ATTENDED",
        "CLAUDE_CODE_ENTRYPOINT",
        "CLAUDE_CODE_SSE_PORT",
        "CLAUDE_JOB_DIR",
        "CLAUDE_PID",
        "CLAUDE_EFFORT",
    }
)
VERSION_TIMEOUT = 30


@dataclass
class Outcome:
    status: str  # ok | schema | timeout | limit | auth | boundary | error
    report: Report | None = None
    calls: list[ToolCall] = field(default_factory=list)
    turns: int | None = None
    duration_ms: int | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    model: str | None = None
    elapsed: float = 0.0
    detail: str = ""


# claude -p 가 MCP 서버 연결을 기다리게 한다(2026-12-13 U5 S7 에서 확인). Claude Code 2.1.346 은 기본으로 기다리지 않아
# 첫 턴의 서버가 모두 'pending' 이고 도구가 0개였다(조사 2번 모두 tool_calls=0). 기다리게 하면 제한(기본 약 30초) 안에
# 못 붙어 'failed' 였으므로 제한도 늘린다. 값은 환경변수로만 받는다(명령줄 옵션이 없음).
# [2026-12-14] 60초 → 120초: PC 가 느릴 때(파일 읽기마다 0.3~0.5초) 서버 하나 import 에 30~45초, 셋이 함께면 60초를
# 넘겨 1~2개가 'failed' 였다. 조사 1회 제한(responder.yaml timeout_seconds)도 함께 240초로 늘렸다.
MCP_WAIT_ENV = {"MCP_CONNECTION_NONBLOCKING": "false", "MCP_TIMEOUT": "120000"}
MCP_TIMEOUT_SECONDS = int(MCP_WAIT_ENV["MCP_TIMEOUT"]) // 1000


def mcp_config(python: str = sys.executable) -> dict[str, Any]:
    """서버 3개를 응답기와 같은 python(같은 가상환경)으로 바로 띄운다. 절대 경로.

    `uv run --frozen --directory ...` 로 띄우면 서버마다 uv 가 가상환경을 확인·잠그느라 세 서버가 붙는 데
    약 60초가 걸렸다. python 을 바로 부르면 약 20초(2026-12-13 측정, claude -p 시작부터 끝까지 77초 → 25초).
    ops_agent 는 가상환경에 설치돼 있어 작업 폴더와 상관없이 import 된다.
    """
    executable = str(Path(python).resolve())
    return {"mcpServers": {name: {"command": executable, "args": ["-m", module]} for name, module in SERVER_MODULES.items()}}


def build_command(claude: list[str], prompt: str, *, model: str, mcp_path: Path, schema: dict[str, Any]) -> list[str]:
    """--bare·--dangerously-skip-permissions·bypassPermissions 는 쓰지 않는다(tests/test_responder_boundary.py)."""
    return [
        *claude,
        "-p",
        prompt,
        "--model",
        model,
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        str(mcp_path),
        "--allowedTools",
        *TOOL_IDS,
        "--restricted",
        "--json-schema",
        json.dumps(schema, separators=(",", ":")),
        "--output-format",
        "stream-json",
        "--verbose",
        "--no-session-persistence",
    ]


def child_env(environ: dict[str, str] | os._Environ[str]) -> dict[str, str]:
    """웹훅·API 키·세션 연결 값을 뺀 환경에 MCP 연결 대기 설정(MCP_WAIT_ENV)을 더한다. 나머지는 그대로 넘긴다."""
    kept = {
        name: value
        for name, value in environ.items()
        if name.upper() not in SECRET_VARS
        and name.upper() not in SESSION_VARS
        and not name.upper().startswith(DROP_PREFIXES)
    }
    return {**kept, **MCP_WAIT_ENV}


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(block.get("text", "")) for block in content if isinstance(block, dict))
    return ""


class StreamParser:
    """stream-json 을 한 줄씩 읽는다. 허용하지 않은 도구가 보이면 violation 을 세우고 멈추라고 답한다."""

    def __init__(self) -> None:
        self.calls: list[ToolCall] = []
        self.result: dict[str, Any] | None = None
        self.rate_limited = False
        self.model: str | None = None
        self.violation = ""
        self.bad_lines = 0
        self._pending: dict[str, tuple[str, dict[str, Any]]] = {}

    def feed(self, line: str) -> bool:
        line = line.strip()
        if not line:
            return True
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            self.bad_lines += 1
            return True
        if not isinstance(event, dict):
            return True
        kind = event.get("type")
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        blocks = message.get("content") if isinstance(message.get("content"), list) else []
        if kind == "system" and event.get("subtype") == "init":
            self.model = event.get("model")
            extra = sorted(set(event.get("tools") or []) - {*TOOL_IDS, STRUCTURED_OUTPUT_TOOL})
            if extra:
                self.violation = f"unexpected tools: {', '.join(extra)[:200]}"
                return False
        elif kind == "assistant":
            for block in blocks:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    name = str(block.get("name"))
                    if name not in TOOL_IDS and name != STRUCTURED_OUTPUT_TOOL:
                        self.violation = f"model called a tool that was not allowed: {name[:80]}"
                        return False
                    arguments = block.get("input") if isinstance(block.get("input"), dict) else {}
                    self._pending[str(block.get("id"))] = (name, arguments)
        elif kind == "user":
            for block in blocks:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    name, arguments = self._pending.pop(str(block.get("tool_use_id")), ("", {}))
                    if name in TOOL_IDS:
                        self.calls.append(
                            ToolCall(
                                tool=name.rsplit("__", 1)[1],
                                arguments=arguments,
                                text=_result_text(block.get("content")),
                                is_error=bool(block.get("is_error")),
                            )
                        )
        elif kind == "rate_limit_event":
            info = event.get("rate_limit_info") if isinstance(event.get("rate_limit_info"), dict) else {}
            status = str(info.get("status", "allowed"))
            if not status.startswith("allowed"):
                self.rate_limited = True
        elif kind == "result":
            self.result = event
        return True


_LIMIT_TEXT = re.compile(r"usage limit|rate limit|limit reached|hit your limit|limit will reset", re.IGNORECASE)
_AUTH_TEXT = re.compile(r"/login|not logged in|log ?in again|authenticat|oauth|credential|invalid api key", re.IGNORECASE)


def classify(parser: StreamParser, returncode: int | None, timed_out: bool, stderr: str) -> str:
    """실패를 나눈다. 한도·로그인 문구는 가정이다(S1 에서 실제 한도 초과·로그인 풀림은 보지 못했다)."""
    if parser.violation:
        return "boundary"
    if timed_out:
        return "timeout"
    result = parser.result
    failed = result is None or bool(result.get("is_error")) or returncode != 0
    if not failed:
        return "ok"
    text = f"{(result or {}).get('result', '')} {(result or {}).get('subtype', '')} {stderr}"
    status_code = (result or {}).get("api_error_status")
    if parser.rate_limited or status_code == 429 or _LIMIT_TEXT.search(text):
        return "limit"
    if status_code in (401, 403) or _AUTH_TEXT.search(text):
        return "auth"
    return "error"


def kill_tree(proc: subprocess.Popen[bytes]) -> None:
    """claude 와 그 자식(MCP 서버 uv·python)까지 끝낸다. claude 만 끝내면 MCP 서버가 남는다."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
            check=False,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def _platform_options() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}  # 예약 작업에서 콘솔 창이 뜨지 않게
    return {"start_new_session": True}  # killpg 로 자식까지 끝내려고


def run(
    command: list[str], *, env: dict[str, str], cwd: Path, timeout: float, on_line: Callable[[str], bool]
) -> tuple[int | None, bool, str]:
    """(종료 코드, 시간 초과 여부, stderr 끝부분). 시간이 지나거나 on_line 이 False 면 프로세스 트리째 끝낸다."""
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            command,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=err,
            cwd=cwd,
            env=env,
            **_platform_options(),
        )
        expired = threading.Event()

        def on_timeout() -> None:
            expired.set()
            kill_tree(proc)

        timer = threading.Timer(timeout, on_timeout)
        timer.daemon = True
        timer.start()
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                if not on_line(raw.decode("utf-8", errors="replace")):
                    kill_tree(proc)
                    break
        finally:
            timer.cancel()
        try:
            code: int | None = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            code = None
        if proc.stdout is not None:
            proc.stdout.close()
        err.seek(0)
        stderr = err.read()[-4000:].decode("utf-8", errors="replace")
    return code, expired.is_set(), stderr


def claude_version(claude: list[str]) -> str:
    try:
        done = subprocess.run(
            [*claude, "--version"],
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=VERSION_TIMEOUT,
            check=False,
            **_platform_options(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    first = done.stdout.decode("utf-8", errors="replace").strip().splitlines()
    return first[0][:60] if done.returncode == 0 and first else "unknown"


def investigate(
    prompt: str, *, claude: list[str], model: str, schema: dict[str, Any], data_dir: Path, timeout: float
) -> Outcome:
    work = data_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    mcp_path = data_dir / "mcp.json"
    mcp_path.write_text(json.dumps(mcp_config(), indent=1), encoding="utf-8")
    command = build_command(claude, prompt, model=model, mcp_path=mcp_path, schema=schema)
    parser = StreamParser()
    started = time.monotonic()
    try:
        code, timed_out, stderr = run(command, env=child_env(os.environ), cwd=work, timeout=timeout, on_line=parser.feed)
    except OSError as error:
        return Outcome(status="error", detail=f"cannot start claude: {error.strerror or error}"[:200])
    outcome = Outcome(status=classify(parser, code, timed_out, stderr), calls=parser.calls, model=parser.model)
    outcome.elapsed = round(time.monotonic() - started, 1)
    result = parser.result or {}
    outcome.turns = result.get("num_turns")
    outcome.duration_ms = result.get("duration_ms")
    outcome.usage = {
        name: value
        for name, value in (result.get("usage") or {}).items()
        if name in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    }
    if outcome.status == "ok":
        try:
            outcome.report = Report.model_validate(result.get("structured_output"))
        except ValidationError as error:
            outcome.status = "schema"
            outcome.detail = f"{error.error_count()} schema error(s)"
    elif outcome.status == "boundary":
        outcome.detail = parser.violation
    elif outcome.status != "timeout":
        outcome.detail = redact(f"exit={code} {str(result.get('result', ''))[:150]} {stderr[-150:]}".strip())
    return outcome
