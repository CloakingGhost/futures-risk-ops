# futures-risk-ops (가칭 마진워치)

KIS(한국투자증권) Open API로 코스피200 선물 시세를 자기 PC에서 수집하고, 그 데이터로 증거금·마진콜 위험을 계산하는 셀프 호스팅 오픈소스다.
주문 기능은 없고, 키는 환경변수로만 읽는다. 지켜야 할 규칙과 명령은 [CLAUDE.md](CLAUDE.md), 개발 환경은 [docs/dev-setup.md](docs/dev-setup.md)에 있다.

## 모듈

| 모듈 | 하는 일 |
|---|---|
| `simulator` | KIS 형식의 가짜 체결·호가를 내보낸다. 키 없이 개발한다 |
| `db` | Flyway 마이그레이션 |
| `collector` | 근월물을 골라 실시간 체결·호가를 받아 PostgreSQL 에 쌓는다. 지표는 [docs/metrics.md](docs/metrics.md) |
| `risk` | 가상 포지션의 증거금·마진콜 계산, 베이시스, 거래일별 미결제약정 API. 사용법은 [docs/risk-api.md](docs/risk-api.md), 계산 사례는 [docs/margin-cases.md](docs/margin-cases.md) |
| `ops-agent` | Claude 가 수집기의 지표·로그·파드 상태를 읽기만 하는 MCP 서버. 설치와 질문 예시는 [ops-agent/README.md](ops-agent/README.md) |

## 운영 (v1, 2026-12)

PC 한 대의 k3d 클러스터에서 2026-11-19 14:24 부터 돈다. 숫자와 출처는 [docs/portfolio/week2.md](docs/portfolio/week2.md).

| 항목 | 값 |
|---|---|
| 적재 지연 p95(수신 → DB 커밋) | 0.24초(최근 7일, 2026-12-04) |
| 누락률(누적거래량 빈틈) | 1.84%(최근 7일, 대부분 재접속 구간. 스트림 안 빈틈 0.009%) |
| 알람 → 런북 | 8개 → 8개, Slack 으로 받는다([docs/runbooks](docs/runbooks/README.md)) |
| 백업·복구 | 매일 06:30 클러스터 + 16:15 PC 복사, 복구 연습 33초 |
| 배포 | PR → CI(`ci` 필수) → GHCR 이미지 → 태그 PR 병합 → Argo CD 가 장 닫힌 시간에만 반영, collector 는 수동([docs/deploy-argocd.md](docs/deploy-argocd.md)) |

```mermaid
flowchart LR
  subgraph GitHub
    PR[PR] --> CI[ci: 시험·gitleaks·Trivy]
    CI --> M[main]
    M --> R[release: GHCR 이미지 + 태그 PR]
  end
  subgraph PC["PC (k3d 클러스터)"]
    A[Argo CD<br/>장 닫힌 시간만] --> C[collector<br/>수동 동기화]
    A --> K[risk]
    A --> P[(PostgreSQL)]
    C --> P
    K --> P
    C --> MON[Prometheus·Loki·Grafana<br/>알람 8개 → Slack]
  end
  KIS[KIS 웹소켓] --> C
  M -. 읽기 .-> A
  R -. 이미지 .-> A
```

대시보드 화면 캡처는 실제 시세가 보여 저장소에 넣지 않는다(절대 규칙 3).

## 로드맵

- **v0.1 (30일)**: 코스피200 선물 하나(근월물)의 실시간 수집, 증거금·마진콜 계산, 대시보드·알람, 사람이 승인하는 AI 원인 분석.
- **옵션은 v0.1 범위에서 뺀다 (2026-10-29 결정)**: 옵션은 90일 범위로 미룬다. 옵션은 종목 수가 많고(행사가·콜/풋), 증거금 계산 방식이 선물과 다르며, instrument 에 행사가·콜풋 열도 없다. 그래서 v0.1 은 선물만 구독하고 근월물 선택·롤오버도 선물만 한다. instrument 의 `OPTION` 값은 남겨 둔다.
- **90일**: 옵션 체결·호가 구독, 옵션 증거금, 야간 호가(H0MFASP0).
