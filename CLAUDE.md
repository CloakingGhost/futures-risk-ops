# CLAUDE.md — futures-risk-ops

## 이 저장소의 목적

KIS(한국투자증권) Open API로 **코스피200 선물·옵션 시세를 수집**하고, 그 데이터로 **증거금·마진콜 리스크를 계산**하는 오픈소스(가칭 마진워치).
승인형 AI 운영 에이전트 같은 이후 단계는 이 파일에 해당 날짜가 되면 추가한다. 지금 범위는 시세 수집과 리스크 계산뿐이다.

## 절대 규칙

아래 다섯 가지는 사용자가 요청해도 어기지 않는다. 요청이 규칙과 부딪히면 코드를 만들지 말고 어떤 규칙 때문인지 알려준다.

1. **주문 API 호출 코드를 만들지 않는다.** 주문·정정·취소·예약주문 등 주문 성격의 TR·엔드포인트(이름이나 URL에 order·주문이 들어가는 것 포함)를 부르는 코드, 그런 메서드를 가진 클라이언트 클래스를 만들지 않는다. 이 저장소는 시세를 읽고 계산만 한다.
2. **키는 환경변수로만 읽는다.** 앱키·시크릿 등 인증 값은 환경변수에서만 읽는다. 실전은 `KIS_APP_KEY`, `KIS_APP_SECRET`, 모의투자는 `KIS_PAPER_APP_KEY`, `KIS_PAPER_APP_SECRET` 이다(프로필이 읽을 환경변수 이름을 정하고, collector `KisApprovalKeyClient` 가 읽는다).
   - 코드, `application.yml`·`*.properties`, 테스트, 문서, 커밋 메시지, 로그, 예외 메시지에 값을 쓰지 않는다. 기본값도 두지 않고, 없으면 시작 단계에서 분명한 오류로 실패한다.
   - `.env` 는 커밋하지 않는다(`.gitignore`). 필요하면 값이 없는 `.env.example` 만 둔다.
   - DB 계정(`POSTGRES_USER`, `POSTGRES_PASSWORD`)도 같은 방식으로 환경변수에서만 읽는다.
   - 응답기(`ops-agent` 의 `ops_agent.responder`)의 Slack 웹훅도 환경변수 `SLACK_AI_WEBHOOK` 에서만 읽는다(2026-12-12 추가). 값은 `.env` 에 두고, 예약 작업 래퍼 `ops-agent/run-responder.ps1` 이 그 한 줄만 자기 프로세스 환경에 넣는다. 응답기는 `.env` 를 열지 않고, `claude`·MCP 서버에 이 값을 넘기지 않는다.
   - 조치 실행기(`ops_agent.actions`, U5)의 Slack 값 `SLACK_APP_TOKEN`·`SLACK_BOT_TOKEN`·`SLACK_APPROVALS_CHANNEL`·`SLACK_MEMBER_ID` 도 환경변수에서만 읽는다(2026-12-13 추가). 예약 작업 래퍼 `ops-agent/run-actions.ps1` 이 이 네 줄만 자기 프로세스 환경에 넣는다. 실행기는 값을 출력·기록하지 않는다.
   - 앱 토큰 회전용 `SLACK_APP_REFRESH_TOKEN`·`SLACK_CLIENT_ID`·`SLACK_CLIENT_SECRET` 도 같은 래퍼가 넘긴다(2026-12-15 사용자 결정, 셋 다 있을 때만). 회전 토큰은 12시간이면 만료되고 refresh 토큰은 일회용이라, 실행기가 갱신해 받은 새 토큰 쌍만 **예외로** 저장소 밖 `%LOCALAPPDATA%\margin-watch\actions\slack-app-token.json` 에 쓴다(`ops_agent/actions/slack_token.py`). `.env` 는 고치지 않고, 이 파일 값도 출력·기록하지 않는다. 비밀값을 파일에 쓰는 곳을 더 늘리지 않는다.
   - 리플레이 응답기(`ops_agent.responder --target replay`, U6)의 웹훅도 실 응답기와 같은 `SLACK_AI_WEBHOOK` 에서만 읽고, `#alerts` 글 맨 앞에 `[연습용]` 을 붙여 구별한다(2026-12-19 사용자 결정, 그 전에는 `SLACK_REPLAY_WEBHOOK`). 래퍼 `run-responder.ps1 -Replay` 가 그 한 줄만 넘기고, 없으면 보고는 파일로만 남는다. 리플레이 DB 비밀번호는 `deploy/replay/up.sh` 가 무작위로 만들어 표준 입력으로만 Secret 에 넘긴다(화면·파일에 남기지 않는다).
   - 시뮬레이터·리플레이어는 키가 필요 없다. 쓸 때 실제 키를 넣지 않는다.
3. **실제 시세 캡처를 저장소와 공개 게시물에 넣지 않는다.** KIS에서 실제로 받은 메시지·화면 캡처·덤프를 커밋, 테스트 리소스, 문서 예시, 이슈·PR 첨부, 블로그·영상으로 올리지 않는다. 테스트와 문서의 데이터는 `simulator` 가 만든 값이나 손으로 만든 합성값만 쓰고, 합성이라고 표시한다.
   - **비밀값 모양의 합성값(키·토큰·비밀번호·웹훅 등)에는 값 안에 대문자 `FAKE` 를 넣는다**(예: `token=FAKETOKEN01`, `KIS_APP_SECRET=FAKEVALUE77`). gitleaks 는 `.gitleaks.toml` 에서 `FAKE` 가 든 값만 예외로 둔다. 무작위처럼 보이는 합성값을 `FAKE` 없이 커밋하면 CI `secrets` 가 실패하고, 이력에 남아 다음 커밋으로 고쳐도 그 PR 은 계속 실패한다(2026-12-11 PR #35). 예외 키워드·경로를 더 늘리지 않는다([docs/ci.md](docs/ci.md) 'gitleaks 가 찾았을 때').
   - **리플레이 파일(U6, 2026-12-15 추가)**: 실 DB 에서 내보낸 체결 파일은 저장소 밖 `margin-watch/local-data/replay/` 에만 둔다(`deploy/replay/export-session.sh` 가 저장소 안 경로를 거절한다). 저장소의 리플레이 파일은 첫 줄이 `# synthetic` 인 합성 파일뿐이고(시험이 확인), 데모·공개 자료는 `--data synthetic` 으로만 만든다.
   - **Claude 프롬프트에 넣는 것은 허용한다.** API 로 받은 시세는 공개 데이터라는 사용자 결정(2026-11-19). 이 규칙이 막는 것은 저장소와 공개 게시물이다(KIS 제휴 안내: 개인 본인 매매용만 허용, 재배포 불가. `margin-watch-plan/sections/04_boundaries.md`). 키·계좌번호는 프롬프트에도 넣지 않는다.
4. **커밋 전에 테스트가 통과해야 한다.** `./gradlew test` 가 통과한 상태에서만 커밋하고(`ops-agent/` 를 바꾼 커밋은 `./ops-agent/check.sh` 도 통과해야 한다, 2026-12-02 추가), 실패하는 테스트를 건너뛰거나 지워서 통과시키지 않는다. 동작을 바꾸면 그 동작을 확인하는 테스트를 같은 커밋에 넣는다. main 병합은 CI(`ci`, `.github/workflows/ci.yml`)가 녹색이어야 한다(2026-12-03 추가, [docs/ci.md](docs/ci.md)).
5. **PR마다 AI 활용 내용을 기록한다.** PR 본문의 'AI 활용' 칸에 맡긴 것 / 직접 바꾼 것 / 검증한 방법을 적는다(`.github/pull_request_template.md`). Claude가 PR을 만들 때는 이 칸을 채우고, 사람이 확인한다.

## 함께 지키는 것

- 매수·매도·목표가 같은 투자 조언 기능을 만들지 않는다. 증거금은 사용자가 입력한 포지션을 계산한 결과만 보여준다.
- 시세를 남에게 다시 보여주는 기능(중앙 서버, 재배포)을 만들지 않는다. 사용자가 자기 키로 자기 PC에서 실행하는 셀프 호스팅만 한다.
- 키, 계좌번호를 Claude 프롬프트에 붙여 넣지 않는다. 실제 시세는 프롬프트에 넣어도 된다(절대 규칙 3 참고).
- 30분 안에 직접 설명할 수 없는 코드는 커밋하지 않는다. 코드를 만들 때 핵심 동작과 가정을 PR·커밋 설명에 적는다.
- 같은 지시를 세 번 반복하지 않는다. 20분 안에 풀리지 않으면 실패한 테스트와 로그를 붙여 원인을 좁히는 질문으로 바꾸고, 그래도 안 되면 작업을 더 작게 쪼갠다.

## 범위 규칙

2026-10-30 추가. Day 4 계획에서 지수 수집이 갑자기 필요해 범위가 크게 늘어난 일이 있어서 정했다.

- **v0.1 은 MVP 다.** 엣지 케이스는 운영에 치명적인 것만 처리한다: 수집이 조용히 멈춤, 증거금·마진콜 오판, 중복·누락 적재, 비밀값 노출. 나머지는 코드와 문서에 '가정' 또는 '남은 일'로 적고 넘어간다.
- **새로 받기 전에 이미 받는 것부터 본다.** 새 테이블, 새 TR, 새 인증 방식을 더하기 전에 이미 받는 데이터(예: 체결 메시지에서 저장하지 않는 필드, `docs/kis-h0ifcnt0.md`)로 풀 수 있는지 확인하고, 그 결과를 계획에 적는다.
- **선행 조건을 먼저 적는다.** 하루 작업을 시작하기 전에 그날 기능이 쓰는 데이터와 설정이 어디서 오는지 적는다. 출처가 없으면 구현 전에 사용자에게 알린다.
- **다음 개발일 계획을 미리 본다.** 하루 구현을 마무리할 때 다음 개발일 계획을 요약해 확인한다. 금요일에는 돌아오는 월요일 계획을 본다(주말은 강사 교육 일정이라 개발이 없다). 오늘 만든 것과 어긋나는 것, 갑자기 새 데이터·인프라가 필요한 것을 먼저 알린다.
- **이월은 맨 앞에, 3건까지.** 끝내지 못한 일은 다음 날 계획 맨 앞에 둔다. 3건을 넘으면 그날 범위를 줄인다.
- **단계는 테스트로 끝을 확인할 수 있는 크기로 쪼갠다.** 단계마다 커밋한다.

## 구조와 명령

| 모듈 | 상태 | 역할 |
|---|---|---|
| `simulator` | 있음 | KIS 형식의 가짜 체결(주간 H0IFCNT0, 야간 H0MFCNT0)과 호가(H0IFASP0)를 웹소켓으로 송출. 속도·지연·끊김·중단·시작 시각을 설정으로 바꾼다 |
| `db` | 있음 | Flyway 마이그레이션 파일만 담는다. 실행은 collector 한 곳에서만 한다. risk 는 Flyway 를 켜지 않는다 |
| `collector` | 있음 | 시작할 때 Flyway 적용, KIS 종목 마스터를 받아 instrument Upsert(시작 + 매일 07:30), 근월물 자동 선택과 만기 롤오버(만기 전날부터 두 월물 겹침 구독), 세션별 TR 전환(주간 H0IFCNT0·H0IFASP0, 야간 H0MFCNT0), 웹소켓 수신·PINGPONG, 재접속 상태 머신(지수 백오프 + 지터, 재구독), 파싱, 세션 캘린더로 거래일·세션 계산, 누락·수신 공백 감지, 장 시간에만 접속(KIS 프로필), tick_trade·tick_quote 배치 적재(체결 중복은 ON CONFLICT DO NOTHING), 거래일 주간장 마감 뒤 KIS 일봉(FHKIF03020100)을 daily_bar 에 upsert(최근 N영업일, [docs/kis-daily-bar.md](docs/kis-daily-bar.md)), 지표 11종(`/actuator/prometheus`, 127.0.0.1:8081) |
| `risk` | 있음 | collector 가 쌓은 tick_trade 를 읽기만 한다(Flyway 끔). 단일 선물 가상 포지션의 손익·위탁/유지증거금·마진콜·마진콜 가격, 베이시스(KIS 체결 메시지 값), 거래일별 미결제약정. REST API 3개와 health, OpenAPI(127.0.0.1:8082, [docs/risk-api.md](docs/risk-api.md)) |

| `deploy` | 있음 | 로컬 쿠버네티스(k3d)와 Helm 차트. `deploy/k3d`(cluster.yaml, up.sh, down.sh, `create-secrets.sh`: `.env` 에서 Secret 둘 만들기, `test-create-secrets.sh`), `deploy/helm/collector`(replicas 1 고정·Recreate·HPA 없음)·`risk`·`postgres`(StatefulSet+PVC, 계정은 Secret 이름만)·`pg-backup`(매일 06:30 pg_dump CronJob+PVC), `deploy/backup`(PC 로 꺼내기·예약 작업 등록·복원 연습 스크립트), `deploy/helm/check.sh`(차트 검사, create-secrets 테스트 포함). 클러스터에 앱을 올리는 순서는 [docs/deploy-k3d.md](docs/deploy-k3d.md). U3 부터 `deploy/argocd`(Argo CD core, AppProject 동기화 창, Application 7개, collector 만 수동 동기화)가 main 을 클러스터에 반영한다. helm 으로 직접 upgrade 하지 않는다([docs/deploy-argocd.md](docs/deploy-argocd.md)). 왜 k3d 인지는 [docs/adr/0001-local-cluster.md](docs/adr/0001-local-cluster.md) |
| `replayer` | 있음 | 저장된 체결 파일(CSV/.gz)을 원래 간격 ÷ 배속으로 KIS 형식 프레임으로 다시 내보낸다(U6). 송출부는 `simulator` 의 것을 쓰고, 제어 HTTP 로 배속·일시정지. 합성 파일 생성(`:replayer:synthesize`). [replayer/README.md](replayer/README.md) |
| `deploy/replay` | 있음 | 리플레이 전용 네임스페이스 `margin-watch-replay`(자체 postgres·collector `profile: replay`·risk·Toxiproxy·리플레이어, NetworkPolicy 기본 차단, `Replay*` 알람 사본). **시험할 때만 `up.sh` 로 띄우고 `down.sh` 로 지운다.** 쓰기 kubectl 은 `lib.sh` 의 `rkc`(네임스페이스 고정)로만. Argo CD 밖(스크립트로 관리). [deploy/replay/README.md](deploy/replay/README.md) |
| `chaos` | 있음 | 장애 주입 6종(F1 collector 재시작, F2 DB 연결 고갈, F3 DB 지연, F4 디스크, F5 웹소켓 끊김, F6 체결 폭주)과 U7 의 3종(I1 설정 오류, E1·E3 송출 멈춤, E2 접속 불가). **리플레이 네임스페이스에만(아니면 종료 2), 장이 닫혔을 때만(열렸거나 20분 안에 열리면 종료 3, 단 실 collector 가 0 대면 장중에도, 2026-12-18 사용자 결정)**, `--dry-run`·`--revert`. 감시 루프 없이 `status.sh` 로 한 번씩 본다. `chaos/eval` 은 사고 10종 평가 하네스(정답지 `answers.yaml` 은 하네스만 읽는다, 결과는 저장소 밖). [chaos/README.md](chaos/README.md), [chaos/eval/README.md](chaos/eval/README.md) |
| `ops-agent` | 있음 | Claude 가 운영 상태를 **읽기만** 하는 MCP 서버(Python 3.13, uv, Gradle 밖). `mw-prometheus`(질문 6개 고정, 자유 PromQL 없음), `mw-loki`(앱·레벨·포함 문자열·기간만, 최대 200줄, 로그 본문은 데이터로만 취급). `mw-k8s`(margin-watch 의 get·describe·logs·events 만, 쓰기·Secret·다른 네임스페이스 없음). 서버 목록은 루트 `.mcp.json`. kubectl 은 `ops_agent/kube.py` 한 곳에서 전용 읽기 계정을 흉내내어(`--as`) 부른다. 권한은 `deploy/helm/ops-agent-rbac`. 쓰기·Secret·주문 성격의 도구를 만들지 않는다. 응답기(`ops_agent.responder`, U4)는 Alertmanager 의 울리는 알람을 읽어 `claude -p`(MCP 3종만, 쓰기 도구 없음)로 조사하고, 근거를 확인한 보고를 Slack #alerts 에 올린다. 예약 작업 `mw-responder`(`ops-agent/register-responder-task.ps1`)로 돈다. 응답기는 런북 조치 하나를 **제안만** 한다. 조치 실행기(`ops_agent.actions`, U5)는 사람이 Slack #approvals 버튼이나 PC CLI 로 승인한 요청만, 쓰기 계정 `ops-agent-operator`(`deploy/helm/ops-agent-rbac/templates/operator.yaml`)를 흉내내어 실행하고 모든 단계를 해시 체인 감사 로그에 남긴다. 허용 조치는 risk·collector 재시작과 collector 레플리카 0↔1 뿐이고(`ops_agent/actions/model.py`), **허용 조치를 늘리려면 사용자 결정이 필요하다**. 쓰기 kubectl 은 `kube.run_kubectl_operator` 하나이고 실행기(`executor.py`)만 부른다. 예약 작업 `mw-actions`(`ops-agent/register-actions-task.ps1`). U6: MCP 3종은 시작할 때 `MW_TARGET_NAMESPACE`(`margin-watch`·`margin-watch-replay` 둘만, 기본 `margin-watch`)로 읽을 네임스페이스 하나를 고르고, 응답기 `--target replay` 는 `Replay*` 알람만 조사해 파일과 `#alerts`(`[연습용]`)로 보고하며 제안을 실행기에 넘기지 않는다. 실행기는 기본으로 `margin-watch` 에만 쓴다. 사람이 `propose --replay` 로 올리고 승인한 요청만 연습 구역 `margin-watch-replay` 에서 실행하며(2026-12-19 사용자 결정), 계정·횟수·지금 값을 구역마다 따로 쓴다(`deploy/replay/manifests/operator-rbac.yaml`). 조사했던 알람이 풀리면 응답기가 기록만 모아 종료 보고를 올린다. [ops-agent/README.md](ops-agent/README.md) |

```
./gradlew test                       # 전체 테스트 (커밋 전 필수)
./gradlew :simulator:test            # 시뮬레이터 테스트만
./gradlew :simulator:run --args="--rate.ticks-per-second=20"   # 시뮬레이터 실행
./gradlew :simulator:run --args="--help"                       # 설정 옵션 목록
./gradlew :collector:bootRun                                   # 시뮬레이터에 붙어 수집 (DB 환경변수 필요)
./gradlew :risk:bootRun                                        # 리스크 API (DB 환경변수 필요, 127.0.0.1:8082)
docker compose --profile app up -d --build                     # DB + collector + risk 컨테이너, KIS 실전 시세 (docs/dev-setup.md)
./deploy/k3d/up.sh [--import]                                  # PC 안 k3d 클러스터 만들기, --import 로 collector·risk 이미지 넣기 (down.sh 로 지움)
./deploy/helm/check.sh                                         # Helm 차트 검사(helm lint·template, collector replicas 1·Recreate 확인)
./deploy/argocd/check.sh                                       # Argo CD 파일 검사(창·Application 7개·collector 수동). 클러스터 작업은 docs/deploy-argocd.md
./ops-agent/check.sh                                           # ops-agent 시험(uv, 클러스터 없이 합성값). ops-agent 를 바꾸면 커밋 전 필수
./deploy/replay/check.sh                                       # 리플레이 환경 검사(가짜 kubectl·helm, 실 collector 렌더 불변)
./chaos/test-chaos.sh                                          # 장애 주입 안전장치 시험(가짜 kubectl, 고정 시각)
./chaos/eval/test-eval.sh                                      # 사고 평가 하네스 시험(채점 규칙·경계, 합성값)
./deploy/replay/up.sh --data synthetic                         # 리플레이 환경 띄우기(시험 때만, 끝나면 down.sh)
```

- CI(`ci`)는 PR·main 푸시마다 위 검사를 리눅스에서 그대로 부르고(`./gradlew test`, `deploy/monitoring/check*.sh`(helm/check.sh 포함), `deploy/gitops/check.sh`, `ops-agent/check.sh`, ps1 문법, `.github/check-workflows.sh`) gitleaks·Trivy 를 더한다. 잡과 버전은 [docs/ci.md](docs/ci.md).
- release(`release`)는 main 에 코드가 들어가면 바뀐 앱 이미지를 `ghcr.io/cloakingghost/futures-risk-ops-<앱>:<커밋 SHA>` 로 올리고, `deploy/gitops/values/<앱>.yaml` 의 태그만 바꾸는 PR 을 연다. 그 태그 PR 을 사람이 병합하는 것이 배포 승인이다. 태그 값은 손으로 고치지 않는다([docs/ci.md](docs/ci.md) 'release').

- 선물만 다룬다. 옵션은 v0.1 범위에서 뺐다(README 로드맵).
- 모듈별 규칙은 각 폴더의 `CLAUDE.md` 에 있다(`collector/`, `db/`, `risk/`, `simulator/`). 그 폴더 파일을 다루기 전에 읽는다.

- Java 17, Gradle 멀티모듈, 패키지는 `com.futuresriskops.<module>`.
- `collector`·`risk` 는 Spring Boot 3 을 쓴다. `simulator` 는 JDK 만 쓴다(`simulator/CLAUDE.md`).
- 개발 중 KIS 승인이나 장 시간을 기다리지 않는다. 먼저 `simulator` 로 만들고 검증한 뒤 실데이터는 설정만 바꿔 연결한다.

## 형식 기준

- KIS 메시지 형식(필드 이름·순서·구분자)은 공식 샘플 저장소(`koreainvestment/open-trading-api`)를 기준으로 한다. 공식 문서나 실제 수신으로 확인하지 못한 값의 의미는 코드와 문서에 "가정"이라고 적는다.
- 주석과 문서는 한국어, 실행 중 출력(로그·CLI 메시지)은 영어로 쓴다(Windows 콘솔 인코딩 문제를 피하려고).

## Claude 작업 방식

2026-11-01 추가. claude.ai 프로젝트 메모리에만 있던 규칙을 VSCode 의 Claude Code 세션도 따르도록 옮겼다. 상세 이력은 [docs/project-memory.md](docs/project-memory.md) 와 `docs/history/` 에 있다.

- **브랜치 이름은 git 관례를 따른다.** `type/short-description` 형식(예: `feat/...`, `fix/...`, `chore/...`, `docs/...`). 새 개발일 작업은 `main` 에서 새 브랜치로 시작한다.
- **푸시, PR 생성, 병합은 사용자 승인 뒤에 한다.** 커밋까지는 해도 되지만 원격에 올리는 일은 사용자가 확인한 뒤에 한다.
- **비밀값은 출력하지도 커밋하지도 않는다.** 절대 규칙 2 와 같다. 터미널 출력, 로그 붙여넣기, 문서 예시에도 값을 쓰지 않는다.
- **계획 문서를 고칠 때 원문을 지우지 않는다.** 바뀐 부분에 `[계획 V2]` 처럼 표시하고, 바뀐 이유와 변경 기록을 같은 문서 안에 남긴다. 계획 문서는 저장소 밖 `margin-watch-plan/sections/11_30day-plan/` 에 있다.
- **소스 코드는 PC 의 `margin-watch/futures-risk-ops` 클론이 기준이다.** VSCode 는 부가 자료(계획 문서, KIS 마스터 파일 등)까지 보려고 상위 `margin-watch/` 를 작업 폴더로 연다. GitHub 에 올리는 것은 `futures-risk-ops/` 뿐이고, git·테스트 명령은 이 폴더 안에서 실행한다.
- **다음 개발일 계획 미리 보기**는 위 범위 규칙을 따른다(금요일에는 월요일 계획).

프로젝트 진행 상황과 결정의 요약은 아래 파일에 있고, 세션 시작 때 함께 읽힌다.

@docs/project-memory.md
