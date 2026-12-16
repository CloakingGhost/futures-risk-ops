# U6 리플레이 응답기 보고 기록 (2026-12-16)

연습 구역 `margin-watch-replay` 에 장애를 넣고, 응답기를 리플레이 모드(`run-responder.ps1 -Replay`, `--once`)로 세 번 돌려 받은 보고 5건을 요약한다. 시각·판정·도구 횟수만 적고 로그 원문·시세 값은 옮기지 않는다. 운영 기록은 [../ops-log/2026-12-16-u6-replay-chaos.md](../ops-log/2026-12-16-u6-replay-chaos.md).

## 조건
- Claude Code 2.1.348, 모델 sonnet(구독). MCP 3종이 `MW_TARGET_NAMESPACE=margin-watch-replay` 로 연습 구역만 읽는다.
- 보고는 `%LOCALAPPDATA%\margin-watch\replay\responder\reports\*.md` 에만(웹훅 없음). 제안 조치는 실행기에 넘기지 않는다.
- 이번 알람은 실제로 넣은 장애라서(시험 알람과 달리) '원인을 맞혔는지'를 판정할 수 있다.

## 결과

| 알람(장애) | 조사 시간 | 턴 | 도구 | 원인 후보 | 판정 |
|---|---|---|---|---|---|
| PodRestartingRepeatedly(F1) | 140초 | 2 | 0 | 0 | **판정 불가**: MCP 3종 연결 시간 초과, 근거 없이 '모름'. 첫 실행이라 가상환경 준비로 늦은 것으로 추정(U5 S7 의 같은 증상) |
| NodeDiskUsageHigh(F4) | 101초 | 4 | 2 | 0 | **못 맞힘(정직)**: 디스크는 도구로 볼 수 없다고 적고 후보를 내지 않음. chaos-disk-fill 파드를 보지 않았다 |
| CollectorMissingVolume(F5) | 136초 | 8 | 6 | 1 | **맞힘(부분)**: 재접속 4번·누락을 지표로 확인, '연결 장애 주입 등'을 언급. Toxiproxy 는 도구가 없어 못 봄 |
| CollectorReconnectsFrequent + CollectorIngestLatencyP95High(F5+F3) | 145초 | 10 | 8 | 2 | **맞힘(부분)**: 두 증상의 시간대를 맞게 묶고 'DB/네트워크 지연 주입 의심', 확신도 낮음 |
| DbConnectionsHigh(F2) | 143초 | 10 | 8 | 1 | **맞힘**: chaos-db-lock 파드의 30분 테이블 락을 로그·파드 목록으로 찾아 원인으로 지목 |

- 5건 모두 `[리플레이]` 머리줄, 런북 링크 = 알람 이름(Replay 접두어 뗌), 근거 버림 0, 제안 조치 없음.
- 첫 보고까지 걸린 시간(알람 시작 → 보고)은 393~1,632초로 길다. 응답기를 상시가 아니라 `--once` 로 늦게 돌렸고 시간당 4건 상한(U4 결정)에 걸렸기 때문이다. 조사 자체는 101~145초.
- 응답기가 본 collector·risk·postgres 로그가 연습 구역에서 0줄이었다. 로그가 있었다면 F3·F5 의 확신도가 올라갔을 것이다(남은 일: Loki 수집 범위).
