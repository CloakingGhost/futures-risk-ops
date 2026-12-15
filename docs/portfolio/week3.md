# 3주차 (U4~U5): AI 가 제안하고 사람이 승인한다

2026-12-13 작성(U5 PR-C), 숫자는 2026-12-15 PR-D 에서 채웠다([../ops-log/2026-12-15-u5-actions.md](../ops-log/2026-12-15-u5-actions.md)). 아래 예시는 모두 합성이다(절대 규칙 3).

## 승인 흐름

AI(Claude)는 읽기 도구로 조사하고 런북 조치 하나를 **제안만** 한다. 클러스터를 바꾸는 것은 사람이 승인한 요청에 한해 실행기가 한다.

```mermaid
flowchart LR
  A["Alertmanager 알람"] --> R["응답기 + Claude\nMCP 읽기 도구 7개"]
  R -->|"보고 + 제안 조치"| S1["Slack #alerts"]
  R -->|"거른 제안: 근거 있는 후보, 런북 조치만"| I[("inbox")]
  I --> X["조치 실행기\n예약 작업 mw-actions"]
  X -->|"승인 메시지: 실행기가 읽은 지금 값"| S2["Slack #approvals"]
  H(("사람")) -->|"승인 · 거부 · 긴급 중단"| S2
  S2 -->|"Socket Mode"| X
  X -->|"다시 확인: 해시 · 만료 · 한 번만 · 가드"| K["kubectl\n쓰기 계정 ops-agent-operator"]
  X --> L[("해시 체인 감사 로그")]
  L -.->|"해시 12자"| S2

  classDef ai fill:#ffe0b2,stroke:#e65100,color:#000
  class R ai
```

| 경계 | 어떻게 지키나 | 확인 |
|---|---|---|
| 모델은 쓰기에 닿지 않는다 | 모델의 도구는 MCP 읽기 7개뿐. 응답기는 실행기 패키지 중 대응표·받은편지함 쓰기만 쓴다 | `ops-agent/tests/test_actions_boundary.py` |
| 승인 없는 실행 0 | 승인 기록(Grant)은 감사 로그의 승인 줄로만 만들어지고, 실행 직전에 파일을 다시 읽어 확인 | `test_actions_executor.py` 의 `card_*`, `verify-audit --check-approvals` |
| 허용 조치는 넷 | risk·collector 재시작, collector 레플리카 0↔1. 그 밖은 kubectl 을 부르기 전에 거절. RBAC 도 두 규칙뿐 | `kube.operator_argv`, `deploy/helm/check.sh` |
| 장 시간 보호 | 세션 중 collector 재시작은 수집이 이미 멈췄을 때만, 종가 단일가·일봉 시각 금지 | `test_actions_guards.py` |
| 기록은 고칠 수 없다 | 줄마다 앞 줄 해시, Slack 에 고정점 | `test_actions_audit.py` |

## 합성 예시 (Slack 승인 메시지)

```
[조치 요청] risk 재시작 [시험: 서버 dry-run, 클러스터 안 바뀜]
요청 a1b2c3d4 · AI 제안 · 만료 14:10 KST(10분)
알람: DbConnectionsHigh
근거: risk 연결 수가 풀 상한에 붙어 있음(후보 1)
지금 값(실행기가 읽음): risk rollout 정상
[승인] [거부] [긴급 중단]
→ 시험: 서버 dry-run 으로만 실행됨(클러스터 변경 없음) · 감사 #12 3f9c0e1a7b2d
```

## 숫자 (2026-12-15)

| 항목 | 숫자 | 출처 |
|---|---|---|
| 알람 → 승인 메시지 | 재지 못함: 시험 알람에서 AI 가 '근거 있는 원인 후보 없음'으로 제안하지 않았다(맞는 판단). 요청 → 게시는 11~16초 | ops-log(U5) |
| 승인 → 실행 완료(rollout) | 실제 risk 재시작 32초(다시 확인 13초 + 재시작·Ready 16.2초) | ops-log(U5) S9 |
| 실제 거부 시험 | 거부·긴급 중단·중단 중 제안·만료 4건·두 번째 승인 2건 모두 실행 없음. 승인자 아님·다른 채널은 시험 코드만 | ops-log(U5) S8 |
| 승인 없는 실행 | 0(실행 4건, 실제 1건) | `verify-audit --check-approvals` |
| collector 되살림(0→1) | 승인 → 확인 11초(KIS 구독까지) | ops-log(U5) S10 |
| 시험 중 고친 것 | PR 4개: MCP 연결 기다리기(#45·#46), 늦은 클릭(#47), 앱 토큰 자동 갱신·5분 다시 띄우기(#48) | |
