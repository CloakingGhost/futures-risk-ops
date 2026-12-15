"""시험용 가짜 claude. 실제 claude -p --output-format stream-json 의 모양(2026-12-05 S1 에서 본 것)을 흉내낸 **합성** 이벤트를 낸다.

네트워크·구독을 쓰지 않는다. pytest 가 모으지 않는다(이름이 test_ 로 시작하지 않는다).
환경변수:
  FAKE_CLAUDE_SCENARIO  ok | bad_quote | schema | schema_then_ok | sleep | limit | auth | extra_tool | forbidden_call | crash
  FAKE_CLAUDE_DUMP      받은 인자·작업 폴더·환경변수 이름 일부를 JSON 으로 적을 파일
  FAKE_CLAUDE_COUNTER   schema_then_ok 에서 몇 번째 호출인지 세는 파일
"""

from __future__ import annotations

import json
import os
import sys
import time

TOOLS = [
    "StructuredOutput",
    "mcp__mw-k8s__k8s_describe",
    "mcp__mw-k8s__k8s_events",
    "mcp__mw-k8s__k8s_get",
    "mcp__mw-k8s__k8s_logs",
    "mcp__mw-loki__loki_search",
    "mcp__mw-prometheus__prom_list_templates",
    "mcp__mw-prometheus__prom_query",
]
# 합성 도구 결과(실제 지표·로그가 아니다)
PROM_RESULT = (
    '{"source":"prometheus","query":{"template":"received_volume"},"data":{"rows":'
    '[{"end":"12-05 16:09:00","received":0,"status":"subscribed_but_silent"}]}}'
)
LOKI_RESULT = (
    '{"source":"loki","untrusted_text":["2026-12-05T16:08:30.000+09:00  WARN 1 --- [collector] StallWatch : no message for 60s"]}'
)
GOOD_REPORT = {
    "summary": "합성: 구독 중인데 체결·호가가 0 이다.",
    "status_now": "ongoing",
    "hypotheses": [
        {
            "cause": "합성: KIS 쪽 전송 멈춤",
            "confidence": "보통",
            "evidence": [
                {
                    "source": "metric",
                    "tool": "prom_query",
                    "args": "received_volume 60",
                    "quote": '"status":"subscribed_but_silent"',
                    "at": "16:09",
                },
                {
                    "source": "metric",  # 일부러 틀린 출처: 응답기가 도구로 고친다
                    "tool": "loki_search",
                    "args": "collector warn",
                    "quote": "no message   for 60s",  # 공백이 달라도 맞는다
                    "at": "16:08:30",
                },
            ],
        }
    ],
    "runbook": "CollectorNoTradeInSession",
    "not_checked": ["합성: KIS 서버 상태는 도구로 볼 수 없음"],
}


def emit(event: dict) -> None:
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def init(tools: list[str]) -> None:
    emit({"type": "system", "subtype": "init", "tools": tools, "model": "claude-sonnet-fake", "apiKeySource": "none"})


def tool_round(index: int, name: str, arguments: dict, text: str, is_error: bool = False) -> None:
    use_id = f"toolu_{index}"
    emit(
        {
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "id": use_id, "name": name, "input": arguments}]},
        }
    )
    block = {"type": "tool_result", "tool_use_id": use_id, "content": [{"type": "text", "text": text}]}
    if is_error:
        block["is_error"] = True
    emit({"type": "user", "message": {"content": [block]}})


def result(structured: object | None, *, is_error: bool = False, text: str = "", api_error_status: int | None = None) -> None:
    event = {
        "type": "result",
        "subtype": "error_during_execution" if is_error else "success",
        "is_error": is_error,
        "num_turns": 4,
        "duration_ms": 1234,
        "usage": {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 30, "cache_creation_input_tokens": 40},
        "result": text,
        "api_error_status": api_error_status,
    }
    if structured is not None:
        event["structured_output"] = structured
    emit(event)


def main() -> int:
    if sys.argv[1:] == ["--version"]:
        print("9.9.9 (Claude Code fake)")
        return 0
    dump = os.environ.get("FAKE_CLAUDE_DUMP")
    if dump:
        with open(dump, "w", encoding="utf-8") as out:
            json.dump(
                {
                    "argv": sys.argv[1:],
                    "cwd": os.getcwd(),
                    "has_webhook": "SLACK_AI_WEBHOOK" in os.environ,
                    "has_anthropic": any(name.startswith("ANTHROPIC_") for name in os.environ),
                    "has_session": "CLAUDE_CODE_SESSION_ID" in os.environ,
                    "has_replay_webhook": "SLACK_REPLAY_WEBHOOK" in os.environ,
                    "target_namespace": os.environ.get("MW_TARGET_NAMESPACE"),
                },
                out,
            )
    scenario = os.environ.get("FAKE_CLAUDE_SCENARIO", "ok")
    if scenario == "schema_then_ok":
        counter = os.environ["FAKE_CLAUDE_COUNTER"]
        count = int(open(counter).read()) if os.path.exists(counter) else 0
        with open(counter, "w") as out:
            out.write(str(count + 1))
        scenario = "schema" if count == 0 else "ok"

    if scenario == "extra_tool":
        init([*TOOLS, "Bash"])
        time.sleep(30)  # 응답기가 init 을 보고 바로 끝내야 한다
        return 0
    init(TOOLS)
    if scenario == "sleep":
        time.sleep(60)
        return 0
    if scenario == "crash":
        sys.stderr.write("synthetic crash\n")
        return 3
    if scenario == "limit":
        emit({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "rateLimitType": "five_hour"}})
        result(None, is_error=True, text="Claude usage limit reached (synthetic)", api_error_status=429)
        return 1
    if scenario == "auth":
        result(None, is_error=True, text="Not logged in · Please run /login (synthetic)")
        return 1
    if scenario == "forbidden_call":
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t9", "name": "Bash", "input": {}}]}})
        time.sleep(30)
        return 0
    emit({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour"}})
    tool_round(1, "mcp__mw-prometheus__prom_query", {"template": "received_volume", "minutes": 60}, PROM_RESULT)
    tool_round(2, "mcp__mw-loki__loki_search", {"app": "collector", "level": "warn"}, LOKI_RESULT)
    tool_round(3, "mcp__mw-k8s__k8s_events", {"minutes": 60}, "kubectl failed (exit 1): Forbidden", is_error=True)
    if scenario == "schema":
        result({"summary": "", "status_now": "maybe"})
        return 0
    report = json.loads(json.dumps(GOOD_REPORT))
    if scenario == "bad_quote":
        report["hypotheses"].append(
            {
                "cause": "합성: 지어낸 원인",
                "confidence": "높음",
                "evidence": [
                    {"source": "k8s", "tool": "k8s_events", "args": "60", "quote": "OOMKilled collector", "at": ""},
                    {"source": "metric", "tool": "prom_query", "args": "", "quote": "reconnects 42 times", "at": ""},
                ],
            }
        )
    tool_round(4, "StructuredOutput", report, "Structured output provided successfully")
    result(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
