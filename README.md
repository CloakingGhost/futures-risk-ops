# futures-risk-ops (가칭 마진워치)

KIS(한국투자증권) Open API로 코스피200 선물 시세를 자기 PC에서 수집하고, **수집에 장애가 나면 AI(Claude)가 원인을 조사해 보고서를 올려 사람의 대응을 돕는** 셀프 호스팅 오픈소스다.

1. **수집:** 근월물의 실시간 체결·호가와 일봉을 PostgreSQL 에 쌓는다.
2. **감지:** 수집 멈춤, 반복 재시작, 디스크 부족 같은 이상을 알람으로 Slack 에 알린다.
3. **조사·보고:** AI 가 지표·로그·파드 상태를 **읽기만** 해서 원인 후보와 근거, 사람이 할 일을 보고한다. 틀릴 수 있어 판단 기준은 [런북](docs/runbooks/)이다.
4. **조치:** AI 는 정해 둔 조치(risk·collector 재시작, collector 켜고 끄기)만 제안할 수 있고, **사람이 승인해야** 실행된다. 설정 오류처럼 재시작으로 낫지 않는 것은 사람이 고친다.

2~4 는 PC 안의 쿠버네티스(k3d) 환경과 Claude 구독이 필요하다. 아래 '빠른 시작'(Docker Compose)에는 들어 있지 않다.
부가 기능으로, 사용자가 입력한 **가상** 포지션의 손익·증거금·마진콜 가격을 계산하는 API 가 있다. 증권 계좌나 예수금을 읽거나 관리하지 않는다.

주문 기능은 없고, 키는 환경변수로만 읽는다. 지켜야 할 규칙과 명령은 [CLAUDE.md](CLAUDE.md), 개발 환경은 [docs/dev-setup.md](docs/dev-setup.md)에 있다.

## 면책

- **투자 조언이 아니다.** 이 프로그램은 매수·매도 판단이나 목표가를 내지 않는다. 증거금·마진콜 값은 사용자가 입력한 가상 포지션을 계산한 결과일 뿐이다.
- **결과에 책임지지 않는다.** 증거금률은 거래소와 증권사가 자주 바꾸고, 수집이 끊기거나 늦으면 계산이 틀릴 수 있다. 실제 증거금·마진콜은 증권사 안내를 따른다. 사용으로 생긴 손실은 사용자 책임이다.
- **주문 기능이 없다.** 주문·정정·취소를 부르는 코드를 두지 않는다. 시세를 읽고 계산만 한다.
- KIS 에서 받은 시세는 본인 키로 본인 PC 에서만 쓴다. 다시 보여주거나 나눠 주는 기능은 없고, 저장소에도 실제 시세를 넣지 않는다.

## 장애가 나면 일어나는 일

```mermaid
flowchart TD
  F[장애 발생<br/>수집 멈춤·반복 재시작·디스크 등] --> P[Prometheus 가 지표로 감지<br/>알람 규칙 8개]
  P --> AM[Alertmanager]
  AM --> S1["Slack #alerts<br/>알람"]
  AM -->|10초마다 읽음| R[응답기]
  RB[(런북<br/>docs/runbooks)] -->|조치 목록| R
  R --> CL[Claude 가 조사<br/>지표·로그·파드 상태 읽기만]
  CL --> V[근거 대조<br/>도구 결과에 없는 인용은 버림]
  V --> S2["Slack #alerts<br/>AI 분석 보고"]
  V -->|조치 제안이 있을 때| X[실행기]
  X --> S3["Slack #approvals<br/>승인 요청"]
  S3 --> H{사람이 승인?<br/>10분 안}
  H -->|승인| E[다시 확인 → 실행 → 결과 확인]
  H -->|거부·만료| N[아무것도 바꾸지 않음]
  E --> L[(감사 로그)]
  S2 -->|설정 오류 등| M[사람이 직접 고침]
```

알람이 풀리면 응답기가 종료 보고를 올린다. 조사는 시간당 4번, 하루 10번까지다.

### AI 는 무엇을 기준으로 판단하나

**기준은 [런북](docs/runbooks/README.md)이다.** 알람 8개마다 런북이 하나씩 있고, '증상 → 확인 명령 → 조치 → 되돌리기 → 보고 대상' 순서로 적혀 있다.
어떤 경우들이 있는지는 **[런북에는 어떤 경우가 있나](docs/runbook-cases.md)** 에 모았다.

- 응답기는 울린 알람의 런북에 있는 **'조치' 목록**을 AI 에게 함께 준다. AI 는 그중 지금 사람이 할 일의 번호를 고르고, 보고에 런북 링크를 붙인다. 가릴 수 없으면 고르지 않는다.
- AI 가 낸 근거는 응답기가 도구의 실제 결과와 대조한다. 근거가 남지 않는 원인 후보는 보고에서 뺀다.
- AI 는 지표·로그·파드 상태를 읽기만 한다. 제안할 수 있는 조치는 네 가지(collector 재시작·켜기·멈춤, risk 재시작)로 코드에 고정돼 있다.
- 설정 오류(환경변수 오타 등)는 어느 변수를 확인해야 하는지까지만 알려 주고, 값은 사람이 고친다.
- 해석은 틀릴 수 있다. 조치 전에 사람이 런북의 확인 명령으로 확인한다.

AI 가 읽는 도구(MCP)의 기능, 모델, 연결하고 직접 써 보는 방법은 **[docs/mcp.md](docs/mcp.md)**.

## 전체 구조

```mermaid
flowchart LR
  KIS[KIS Open API<br/>웹소켓·REST]
  subgraph PC["내 PC"]
    subgraph K3D["k3d 클러스터"]
      subgraph APP["margin-watch"]
        C[collector]
        DB[(PostgreSQL)]
        K[risk API]
        B[pg-backup<br/>매일 06:30]
      end
      subgraph MONNS["monitoring"]
        PR[Prometheus]
        LO[Loki ← Alloy]
        AM[Alertmanager]
        G[Grafana]
      end
    end
    R[AI 응답기]
    CL[Claude<br/>claude -p]
    subgraph MCPS["MCP 서버 (stdio, 읽기 전용)"]
      MP[mw-prometheus]
      ML[mw-loki]
      MK[mw-k8s]
    end
    X[승인 실행기]
    BK[PC 백업 복사본<br/>매일 16:15]
  end
  SL[Slack]
  U((사람))
  KIS --> C
  C --> DB
  K --> DB
  DB --> B --> BK
  C -->|지표| PR
  K -->|지표| PR
  APP -.->|로그| LO
  PR --> AM --> SL
  PR --> G
  LO --> G
  AM --> R
  R -->|조사 시킴| CL
  CL --> MP & ML & MK
  MP -.->|읽기만| PR
  ML -.->|읽기만| LO
  MK -.->|읽기만| APP
  U -.->|직접 물어볼 때| CL
  R --> SL
  R -->|제안| X
  X <-->|승인 요청·버튼| SL
  X -->|승인된 조치만| APP
  U <--> SL
  U --> G
```

MCP 서버는 네트워크 서버가 아니다. Claude 가 필요할 때 PC 에서 띄우고 끝나면 꺼지며, 여는 포트가 없다([docs/mcp.md](docs/mcp.md)).

배포는 따로 흐른다.

```mermaid
flowchart LR
  PR[PR] --> CI[ci<br/>시험·gitleaks·Trivy] --> M[main]
  M --> RL[release<br/>GHCR 이미지 + 태그 PR]
  RL -->|사람이 태그 PR 병합| M
  M -->|Argo CD 가 읽음<br/>장이 닫힌 시간만| CL[k3d 클러스터<br/>collector 는 수동 동기화]
  RL -.->|이미지 내려받기| CL
```

시험할 때만 띄우는 **연습 구역**(`margin-watch-replay`)은 합성 데이터로 따로 돌고, 여기에만 일부러 장애를 넣는다([demo/README.md](demo/README.md), [chaos/README.md](chaos/README.md)).

## 기술 스택

| 영역 | 사용 |
|---|---|
| 언어·빌드 | Java 17, Gradle 8.14.3(멀티모듈), Python 3.13 + uv(ops-agent) |
| 앱 | Spring Boot 3.5.16(collector, risk), JDK 만 쓰는 simulator |
| 데이터 | PostgreSQL 16, Flyway |
| 시험 | JUnit, Testcontainers, pytest, Toxiproxy(연습 구역) |
| 실행 환경 | Docker Compose, k3d(k3s v1.32.5), Helm |
| 관측 | Prometheus·Alertmanager·Grafana(kube-prometheus-stack 92.18.0), Loki 7.5.0, Alloy 1.15.0 |
| AI | Claude Code(`claude -p`), MCP 읽기 서버 3개(지표·로그·쿠버네티스, [docs/mcp.md](docs/mcp.md)) |
| 배포 | GitHub Actions, GHCR, Argo CD 3.4.16(core), gitleaks, Trivy |
| 알림·승인 | Slack(Incoming Webhook, Socket Mode) |

## 빠른 시작 (KIS 키 없이, 합성 시세)

**쓰기만 하려면 [docs/local-guide.md](docs/local-guide.md)** 를 본다(Docker 만 있으면 된다. Windows PowerShell 명령, 실제 시세 전환, 직접 챙길 것 포함). 아래는 시험까지 함께 돌리는 개발자용이다.

시뮬레이터(가짜 시세를 내보내는 작은 서버)와 PostgreSQL 로 처음부터 끝까지 돌려 본다. KIS 계정과 키는 필요 없다.

필요한 것: Git, JDK 17 이상, Docker(Compose 포함), Bash(Linux·macOS·Codespaces·Git Bash), `openssl`·`curl`. Windows 는 저장소 경로에 한글이 없어야 한다. 도구 버전은 `./scripts/check-env.sh`(Windows PowerShell 은 `scripts\check-env.ps1`)로 확인한다.

```bash
git clone https://github.com/CloakingGhost/futures-risk-ops.git
cd futures-risk-ops

# 1. 시험. DB 시험은 Docker 로 임시 PostgreSQL 을 띄운다. Docker 에 못 붙으면 실패하지 않고 건너뛴다
./gradlew test

# 2. 로컬 DB 계정(이 PC 전용, 비밀번호는 무작위)과 시뮬레이터 설정을 .env 에 만든다. 이미 있으면 그대로 둔다
[ -f .env ] || printf 'POSTGRES_USER=margin\nPOSTGRES_PASSWORD=%s\nCOLLECTOR_PROFILE=default\nRISK_SOURCE=SIMULATOR\n' "$(openssl rand -hex 16)" > .env

# 3. PostgreSQL, 시뮬레이터, collector, risk 를 띄운다(처음 빌드는 몇 분 걸린다)
docker compose --profile app --profile sim up -d --build --wait

# 4. 확인: 합성 시세의 최신 베이시스, 가상 포지션의 증거금 계산
curl http://127.0.0.1:8082/api/risk/basis
curl -s -X POST http://127.0.0.1:8082/api/risk/margin/simulate -H 'Content-Type: application/json' \
  -d '{"side":"LONG","contracts":1,"basePrice":400.00,"deposit":30000000}'

# 5. 끄기(DB 데이터는 남는다. -v 를 붙이면 지운다)
docker compose --profile app --profile sim down
```

장애 대응 흐름을 화면에서 눌러 보려면 [demo/README.md](demo/README.md)(k3d 연습 구역이 필요하고, `--fake` 는 화면만 본다).

API 화면은 `http://127.0.0.1:8082/swagger-ui.html`([docs/risk-api.md](docs/risk-api.md)). 실제 시세(KIS)로 바꾸는 방법과 `./gradlew bootRun` 으로 띄우는 방법은 [docs/dev-setup.md](docs/dev-setup.md).

## 환경변수

저장소 루트의 `.env` 에 넣는다. 처음이면 `.env.example` 을 복사한다. `.env` 는 커밋하지 않고, 값은 화면·로그·채팅에 붙이지 않는다.

### 필수

| 변수 | 언제 필요한가 |
|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | 항상 |
| `KIS_APP_KEY`, `KIS_APP_SECRET` | 실전 시세(`COLLECTOR_PROFILE` 을 비우거나 `kis`) |
| `KIS_PAPER_APP_KEY`, `KIS_PAPER_APP_SECRET` | 모의투자(`kis-paper`) |

합성 시세(`default`)만 쓰면 KIS 키는 필요 없다. 모의투자용 두 줄은 `.env.example` 에 없어서 직접 더한다.

### 선택: 값이 정해진 것

| 변수 | 받는 값 | 비우면 |
|---|---|---|
| `COLLECTOR_PROFILE` | `kis`(실전), `kis-paper`(모의투자), `default`(시뮬레이터) | `kis` |
| `RISK_SOURCE` | `KIS`, `KIS_PAPER`, `SIMULATOR`(`REPLAY` 는 연습 구역 전용). 위 프로필과 짝을 맞춘다 | `KIS` |
| `DAILY_CLOSE_RUN_ON_START` | `true`, `false` | `false` |
| `DAILY_CLOSE_MARKETS` | `F`(주간), `CM`(야간), `F,CM` | `F` |
| `DAILY_CLOSE_LOOKBACK_DAYS` | 1~100 | `5` |

이 표는 Docker Compose 로 띄울 때 쓴다. `COLLECTOR_PROFILE` 과 `RISK_SOURCE` 가 짝이 안 맞으면 수집은 돼도 risk 가 데이터를 못 찾는다.

### 선택: Slack 과 AI (운영 전체를 띄울 때)

| 변수 | 쓰는 곳 |
|---|---|
| `SLACK_ALERTS_WEBHOOKS` | 알람 받기. Slack Incoming Webhook 주소 |
| `SLACK_AI_WEBHOOK` | AI 분석 보고 받기 |
| `SLACK_APP_TOKEN`, `SLACK_BOT_TOKEN` | 승인 버튼(실행기) |
| `SLACK_APPROVALS_CHANNEL`, `SLACK_MEMBER_ID` | 승인 채널 ID, 승인할 수 있는 사람의 ID |
| `SLACK_APP_REFRESH_TOKEN`, `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET` | 앱 토큰 회전을 켠 앱만. 셋 다 넣거나 셋 다 비운다 |

`SLACK_ALERTS_CHANNEL`, `SLACK_INCIDENTS_CHANNEL` 은 지금 읽는 코드가 없어 비워 둬도 된다.

collector 는 시작할 때 환경변수 **이름**을 검사한다. `COLLECTOR_` 로 시작하는 모르는 이름, KIS·DB 변수의 철자 오타, DB 계정 누락이 있으면 `bad environment` 를 남기고 시작하지 않는다. 값이 맞는지는 검사하지 않는다.

## 정식 이용

빠른 시작을 해 봤다면 먼저 끈다: `docker compose --profile app --profile sim down`. **같은 KIS 키로 collector 를 두 곳에서 돌리지 않는다.**

아래는 실전 시세 기준이다. `.env` 에 KIS 키를 넣고, `COLLECTOR_PROFILE` 과 `RISK_SOURCE` 줄은 지우거나 비운다.

### 가. 실제 시세 수집과 계산 API 만 (알람·AI 없음)

```bash
docker compose --profile app up -d --build --wait
docker compose --profile app logs -f collector     # 장 시간이면 구독 로그, 끝내기 Ctrl+C
docker compose --profile app down                  # 끄기
```

### 나. 운영 전체 (알람·AI 분석·승인 조치)

필요한 것: Docker Desktop, k3d, kubectl, Helm, Git Bash, uv, 로그인한 Claude Code, Slack 워크스페이스. 1~7 은 Git Bash 에서 저장소 루트 기준이다.

```bash
# 1. 이미지와 클러스터
docker compose --profile app build
./deploy/k3d/up.sh --import

# 2. .env 의 KIS·DB 값을 클러스터의 Secret 으로
./deploy/k3d/create-secrets.sh

# 3. DB
K=k3d-margin-watch
helm install postgres deploy/helm/postgres --kube-context $K -n margin-watch --create-namespace

# 4. 모니터링 (Grafana 비밀번호는 직접 정한다)
kubectl --context $K create namespace monitoring
read -rs -p 'Grafana password: ' GF; echo
kubectl --context $K -n monitoring create secret generic grafana-admin \
  --from-literal=admin-user=admin --from-literal=admin-password="$GF"; unset GF
./deploy/monitoring/create-slack-secret.sh
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update
helm install kube-prometheus-stack prometheus-community/kube-prometheus-stack --version 92.18.0 \
  --kube-context $K -n monitoring -f deploy/monitoring/kube-prometheus-stack-values.yaml
helm install loki grafana/loki --version 7.5.0 --kube-context $K -n monitoring -f deploy/monitoring/loki-values.yaml
helm install alloy grafana/alloy --version 1.15.0 --kube-context $K -n monitoring -f deploy/monitoring/alloy-values.yaml
kubectl --context $K apply -f deploy/monitoring/grafana-datasource-loki.yaml

# 5. 앱
helm install collector deploy/helm/collector --kube-context $K -n margin-watch \
  -f deploy/argocd/values/collector.yaml --set-file sessionCalendar=config/session-calendar.yaml
helm install risk deploy/helm/risk --kube-context $K -n margin-watch -f deploy/argocd/values/risk.yaml

# 6. 알람 규칙, 대시보드, 백업, AI 읽기 권한
helm install margin-watch-rules deploy/helm/margin-watch-rules --kube-context $K -n monitoring
helm install margin-watch-dashboards deploy/helm/margin-watch-dashboards --kube-context $K -n monitoring
helm install pg-backup deploy/helm/pg-backup --kube-context $K -n margin-watch
helm install ops-agent-rbac deploy/helm/ops-agent-rbac --kube-context $K -n margin-watch

# 7. 확인
kubectl --context $K get pods -A
./deploy/monitoring/drill-alerts.sh --send --only CollectorNoTradeInSession   # Slack 에 [시험] 알람 1개와 해소 1개
```

```powershell
# 8. AI 응답기와 승인 실행기 (PowerShell, 저장소 루트)
cd ops-agent; uv sync --frozen; cd ..
powershell -ExecutionPolicy Bypass -File ops-agent\register-responder-task.ps1
Start-ScheduledTask -TaskName mw-responder
powershell -ExecutionPolicy Bypass -File ops-agent\register-actions-task.ps1
Start-ScheduledTask -TaskName mw-actions
```

화면은 포트를 잠깐 열어서 본다.

```bash
kubectl --context k3d-margin-watch -n margin-watch port-forward svc/risk 8082:8082
kubectl --context k3d-margin-watch -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80
```

2·3·5 의 순서는 2026-11-19 에 실제로 설치하며 확인했다. 나머지는 각 문서의 명령을 모은 것이고, **새 PC 에서 1~8 을 처음부터 통째로 해 보지는 않았다.** 막히면 단계별 문서를 본다: [클러스터](docs/deploy-k3d.md)(백업·복원 포함), [배포 자동화 Argo CD](docs/deploy-argocd.md)(선택), [응답기·실행기](ops-agent/README.md)(Slack 앱 설정 포함).

## 자주 묻는 것

**KIS 계정이 없어도 되나?** 된다. 위 빠른 시작은 합성 시세만 쓴다. 실제 시세는 본인의 KIS Open API 키가 있어야 받는다.

**자동 매매를 할 수 있나?** 할 수 없다. 주문 코드가 없고, 넣지 않는 것이 이 저장소의 규칙이다.

**계좌를 연결하나?** 연결하지 않는다. 계좌번호를 읽는 곳이 없다. 포지션은 사용자가 직접 입력한다.

**옵션이나 주식선물도 되나?** v0.1 은 코스피200 선물만 다룬다.

**`./gradlew test` 는 성공했는데 DB 시험이 안 돈 것 같다.** Docker 가 꺼져 있으면 DB 시험은 건너뛴다. `<모듈>/build/test-results` 나 `<모듈>/build/reports/tests/test/index.html` 에서 skipped 가 0 인지 본다.

**증거금률이 증권사 앱과 다르다.** 설정값(`risk/src/main/resources/application.yml` 의 `risk.margin.*`)은 2026-10 기준이다. 매달 확인해 고쳐야 한다.

## 모듈

| 모듈 | 하는 일 |
|---|---|
| `simulator` | KIS 형식의 가짜 체결·호가를 내보낸다. 키 없이 개발한다 |
| `db` | Flyway 마이그레이션 |
| `collector` | 근월물을 골라 실시간 체결·호가를 받아 PostgreSQL 에 쌓는다. 지표는 [docs/metrics.md](docs/metrics.md) |
| `risk` | 가상 포지션의 증거금·마진콜 계산, 베이시스, 거래일별 미결제약정 API. 사용법은 [docs/risk-api.md](docs/risk-api.md), 계산 사례는 [docs/margin-cases.md](docs/margin-cases.md) |
| `replayer` | 저장된 체결 파일을 배속으로 다시 내보낸다. 연습 구역 시험용([replayer/README.md](replayer/README.md)) |
| `ops-agent` | Claude 가 지표·로그·파드 상태를 읽고 알람을 조사하는 도구. 조치는 사람이 승인한 것만 따로 실행한다([ops-agent/README.md](ops-agent/README.md)) |
| `chaos` | 연습 구역에만 일부러 장애를 넣는 스크립트([chaos/README.md](chaos/README.md))와 AI 보고 평가([chaos/eval](chaos/eval/README.md)) |
| `demo` | 연습 구역에서 장애를 눌러 보고 AI 보고와 복구를 확인하는 화면([demo/README.md](demo/README.md)) |
| `deploy` | k3d 클러스터, Helm 차트, 모니터링, Argo CD, 백업 스크립트 |

## 운영 (v1, 2026-12)

PC 한 대의 k3d 클러스터에서 2026-11-19 14:24 부터 돈다. 숫자와 출처는 [docs/portfolio/week2.md](docs/portfolio/week2.md).

| 항목 | 값 |
|---|---|
| 적재 지연 p95(수신 → DB 커밋) | 0.24초(최근 7일, 2026-12-04) |
| 누락률(누적거래량 빈틈) | 1.84%(최근 7일, 대부분 재접속 구간. 스트림 안 빈틈 0.009%) |
| 알람 → 런북 | 8개 → 8개, Slack 으로 받는다([docs/runbooks](docs/runbooks/README.md)) |
| 백업·복구 | 매일 06:30 클러스터 + 16:15 PC 복사, 복구 연습 33초 |
| 배포 | PR → CI(`ci` 필수) → GHCR 이미지 → 태그 PR 병합 → Argo CD 가 장 닫힌 시간에만 반영, collector 는 수동([docs/deploy-argocd.md](docs/deploy-argocd.md)) |

대시보드 화면 캡처는 실제 시세가 보여 저장소에 넣지 않는다(절대 규칙 3).

## 로드맵

- **v0.1 (30일)**: 코스피200 선물 하나(근월물)의 실시간 수집, 대시보드·알람, 사람이 승인하는 AI 원인 분석, 가상 포지션의 증거금·마진콜 계산. 구현했고 `v0.1.0` 태그는 아직 붙이지 않았다.
- **옵션은 v0.1 범위에서 뺀다 (2026-10-29 결정)**: 옵션은 90일 범위로 미룬다. 옵션은 종목 수가 많고(행사가·콜/풋), 증거금 계산 방식이 선물과 다르며, instrument 에 행사가·콜풋 열도 없다. 그래서 v0.1 은 선물만 구독하고 근월물 선택·롤오버도 선물만 한다. instrument 의 `OPTION` 값은 남겨 둔다.
- **90일**: 옵션 체결·호가 구독, 옵션 증거금, 야간 호가(H0MFASP0).

## 기여·보안·라이선스

- 바뀐 내용: [CHANGELOG.md](CHANGELOG.md)
- 보안 문제는 공개 이슈로 올리지 말고 [SECURITY.md](SECURITY.md) 의 방법으로 알려 준다.
- 라이선스: [Apache License 2.0](LICENSE).
