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

API 화면은 `http://127.0.0.1:8082/swagger-ui.html`([docs/risk-api.md](docs/risk-api.md)). 실제 시세(KIS)로 바꾸는 방법과 `./gradlew bootRun` 으로 띄우는 방법은 [docs/dev-setup.md](docs/dev-setup.md).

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

## 기여·보안·라이선스

- 바뀐 내용: [CHANGELOG.md](CHANGELOG.md)
- 보안 문제는 공개 이슈로 올리지 말고 [SECURITY.md](SECURITY.md) 의 방법으로 알려 준다.
- 라이선스: [Apache License 2.0](LICENSE).
