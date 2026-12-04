"""응답기(responder): 우리 알람이 울리면 Claude(claude -p, 구독)가 읽기 전용 MCP 3종만 써서 조사하고, 검증한 보고를 Slack 에 올린다.

MCP 도구가 아니다. 모델에게는 MCP 읽기 도구 7개만 주고, Slack 에 쓰는 것은 응답기 코드다(외부 알림).
흐름: poll(Alertmanager 읽기) → batch(묶기·상한) → investigate(claude -p) → verify(근거 대조) → slack(가림·이스케이프·전송).
"""
