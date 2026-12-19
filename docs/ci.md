# CI (`.github/workflows/ci.yml`)와 release (`.github/workflows/release.yml`)

2026-12-03 추가(U3 PR-A). PR 과 main 푸시마다 저장소의 기존 검사를 리눅스 러너에서 그대로 부르고, 비밀값 검사(gitleaks)와 이미지 취약점 검사(Trivy)를 더한다. 검사 내용은 각 스크립트에 있고 워크플로는 부르기만 한다. 검사를 줄여서 통과시키지 않는다(절대 규칙 4).

## 잡

| 잡 | 하는 일 | 필요한 것 |
|---|---|---|
| `gradle` | `./gradlew test`. 실패하면 시험 보고서를 아티팩트로 7일 보관(합성 데이터만) | JDK 17(temurin), Docker(Testcontainers) |
| `charts` | `deploy/monitoring/check.sh`(끝에 `deploy/helm/check.sh` 포함), `check-dashboards.sh`, `check-logging.sh`, `deploy/gitops/check.sh`·`deploy/argocd/check.sh`와 그 시험(GHCR 태그 값, Argo CD 파일) | helm 4.3.2, helm 저장소 grafana·prometheus-community, Docker(promtool·Loki·Alloy 이미지), python3 |
| `ops-agent` | `ops-agent/check.sh`(`uv run --frozen pytest`) | uv 0.8.5, Python 3.13 |
| `scripts` | `.github/check-workflows.sh`와 그 시험, `.github/retry-on-429.sh` 시험, `.github/release/` 스크립트 시험, 설치 점검 스크립트 시험(`scripts/test-check-env.sh`·`.ps1`), `deploy/backup/*.ps1` 문법(파서로 읽기만, 실행하지 않음) | bash, pwsh(러너에 있음) |
| `secrets` | gitleaks. PR 은 그 PR 의 커밋(`base..head`)만, main 푸시·수동 실행은 전체 이력. 찾은 값은 `--redact` 로 가린다 | Docker |
| `images` | collector·risk 이미지를 빌드만 하고(올리지 않음) Trivy 로 검사. 고칠 수 있는 HIGH·CRITICAL 이 있으면 실패 | Docker |
| `ingest-repeat` | 수동 실행(`workflow_dispatch`)에서 `repeat-ingest` 를 1~10 으로 줄 때만. `IngestThroughputTest` 를 N번 돌려 실패 수를 요약에 적는다 | JDK 17 |
| `ci` | 위 잡이 모두 성공했는지 모은다(`ingest-repeat` 는 건너뛰어도 된다). **필수 검사로 거는 것은 이 잡 하나** | |

수동 실행: `gh workflow run ci.yml --ref <브랜치> -f repeat-ingest=10` (저장소 쓰기 권한이 있는 사람만).

## release (`.github/workflows/release.yml`)

2026-12-04 추가(U3 PR-B). main 에 코드가 들어가면 이미지를 GHCR 에 올리고, 배포 값의 태그를 바꾸는 PR 을 연다. **배포 승인은 사람이 그 태그 PR 을 병합하는 것이다.** main 은 PR 필수라 워크플로가 main 에 직접 커밋하지 않는다.

| 잡 | 하는 일 | 권한 |
|---|---|---|
| `changes` | `.github/release/changed-apps.sh <before> <after>` 로 다시 만들 앱을 고른다. 수동 실행·첫 푸시는 둘 다 | 읽기 |
| `image` | 앱마다 빌드(ci 와 같은 미러·429 재시도) → Trivy(ci 와 같은 기준, 실패하면 올리지 않음) → `ghcr.io/cloakingghost/futures-risk-ops-<앱>:<커밋 SHA 40자>` 푸시. 라벨 `org.opencontainers.image.source` 로 패키지를 저장소에 잇는다 | `packages: write` |
| `tag-pr` | 브랜치 `chore/image-tag-<짧은 SHA>` 에서 `deploy/gitops/values/<앱>.yaml` 의 `tag` 한 줄만 바꾸고(`.github/release/set-image-tag.sh`) `deploy/gitops/check.sh --released` 를 통과하면 PR 을 연다 | `contents`·`pull-requests: write` |

앱 고르는 기준(jar 에 들어가는 것):

| 바뀐 경로 | 다시 만드는 앱 |
|---|---|
| `collector/`, `db/`(마이그레이션이 collector jar 에 들어간다), `config/`(세션 캘린더) | collector |
| `risk/` | risk (`db` 는 risk 의 시험에만 쓰여 jar 에 없다) |
| 루트 `build.gradle`, `settings.gradle`, `gradle/`, `gradlew` | 둘 다 |
| 그 밖(`docs/`, `.md`, `deploy/`, `.github/`) | 없음 |

- **무한 반복 없음**: 태그 PR 의 병합은 `deploy/gitops/values/` 만 바꾸므로 `paths-ignore` 에 걸려 release 가 돌지 않는다. 문서만 바꾼 병합도 마찬가지다.
- **태그 PR 의 ci**: 봇(`github-actions`)이 연 PR 의 `pull_request` 실행은 **승인 대기(`action_required`)** 로 만들어진다. PR 화면에서 **Approve and run workflows** 를 누르면 돌고, 그 결과가 필수 검사 `ci` 를 채운다. 버튼이 없으면 PR 을 닫았다 다시 연다(사람이 한 일이라 돈다).
  - 2026-12-04 확인(태그 PR #31): 처음에는 `gh workflow run ci.yml --ref <브랜치>` 로 `ci` 를 불렀다. 그 실행은 같은 커밋에서 모두 성공하고 check run 도 붙었지만, PR 에 연결되지 않아 검사 목록이 비고 병합이 `BLOCKED` 였다. 그래서 dispatch 를 뺐다(러너 시간만 쓴다). 계획서의 미확인 항목 'dispatch 로 돈 ci 가 필수 검사를 채우는지'의 답은 '아니다'.
- **태그**: 커밋 SHA 40자만. `latest`·짧은 SHA 는 `set-image-tag.sh`·`deploy/gitops/check.sh` 가 거절한다. 값 파일의 처음 태그(0 40개)는 '아직 올린 이미지 없음'이다.
- **차트 기본값은 그대로**: `deploy/helm/<앱>/values.yaml` 의 `local`·`Never` 는 PC 개발용(`k3d image import`)이다. Argo CD 만 `deploy/gitops/values/` 를 더한다(PR-C).
- 겹친 병합은 차례로 돈다(`concurrency: release`). 더 새로운 태그 PR 이 있으면 옛 것은 닫는다.

사용자 설정(한 번):
1. Settings → Actions → General → Workflow permissions → **Allow GitHub Actions to create and approve pull requests**. PR 생성에 필요하다(자동 승인에는 쓰지 않는다, main 은 사람이 병합).
2. 첫 release 뒤 GitHub 프로필 → Packages → `futures-risk-ops-collector`·`futures-risk-ops-risk` → Package settings → **Change visibility → Public**. 처음 올린 패키지는 비공개이고, 공개로 바꾸면 되돌릴 수 없다(사용자 동의 2026-12-03). 이미지에는 jar 만 있고 키·시세는 없다. 공개 전에는 클러스터를 GHCR 이미지로 바꾸지 않는다(받기 실패로 collector 가 내려간 채 남는다).

### 첫 release 결과 (2026-12-04, U3 S5·S6)
- PR #30 병합(1741218): 앱 코드가 바뀌지 않아 `changes` 만 돌았다(이미지 없음). 첫 이미지는 수동 실행(`gh workflow run release.yml --ref main`)으로 만들었다. 두 앱 빌드·Trivy·푸시·태그 PR 까지 약 2분 반.
- 사용자가 두 패키지를 Public 으로 바꾼 뒤 `docker logout ghcr.io` 상태에서 manifest 조회(두 앱)와 `docker pull`(risk, 138MB)이 됐다. 라벨 `revision` 이 커밋과 같고 `source` 가 이 저장소다.
- 태그 PR #31: 바뀐 것은 값 파일 두 줄. `ci` 는 위 'Approve and run' 뒤에 돌았다. 처음 실행에서 `IngestThroughputTest` 가 실패했는데, 원인은 시뮬레이터가 첫 구독자를 붙이기 전에 첫 체결을 보내던 경쟁 조건이었다(PR #32 에서 고침, 재현 시험 추가). 다시 돌려 녹색.
- 반복 없음: #31 병합(4ccfdf5)에서는 release 가 아예 돌지 않았다(`paths-ignore`). #32 병합(1769aeb, 시뮬레이터만)에서는 `changes` 만 돌고 이미지·태그 PR 을 건너뛰었다.

## 고정한 버전

외부 액션은 태그가 아니라 **커밋 SHA 40자**로 부르고 같은 줄 주석에 버전을 적는다. 2026-03-19~23 Trivy 공급망 사고(GHSA-69fq-xp46-6x23)에서 trivy-action 태그 76개가 바뀌어 비밀을 훔치는 코드가 돌았다. 태그는 옮길 수 있지만 커밋 SHA 는 옮길 수 없다. 같은 이유로 gitleaks·Trivy 는 컨테이너 이미지를 **다이제스트(sha256)** 로 부른다(액션을 쓰지 않는다. gitleaks-action 은 MIT 가 아닌 자체 라이선스다).

| 무엇 | 버전 | 릴리스 날짜 | 고정 값 |
|---|---|---|---|
| actions/checkout | v7.0.1 | 2026-07-20 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| actions/setup-java | v6.3.0 | 2026-11-14 | `d1374f8ac74474200d16ef8ecee22c7ae7a51880` |
| gradle/actions/setup-gradle | v6.4.1 | 2026-10-28 | `8da46b539cd8fe6ab27ca75128919a18d757604c` |
| astral-sh/setup-uv | v10.3.3 | 2026-10-28 | `68559e99cc807c1eb7e9238fd43a15bba460eec2` |
| azure/setup-helm | v5.1.0 | 2026-11-09 | `2f5e7bc67f1f9972ab16657bb795f36d8f04de0e` |
| actions/upload-artifact | v7.0.2 | 2026-10-07 | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` |
| gitleaks 이미지 | v8.30.1 | 2026-03-21 | `sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f` |
| Trivy 이미지 | 0.76.2 | 2026-11-05 | `sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb` |
| helm | v4.3.2 | | PC 와 같다(`docs/history/open-items.md`) |
| 러너 | `ubuntu-24.04` | | `ubuntu-latest` 를 쓰지 않는다(판이 말없이 바뀌지 않게) |

액션 SHA 는 `gh api repos/<소유자>/<저장소>/commits/<태그> -q .sha` 로, 이미지 다이제스트는 `docker buildx imagetools inspect <이미지>:<태그>` 로 얻었다(2026-12-03, 이미지는 ghcr.io 와 Docker Hub 의 다이제스트가 같음을 확인).

### 버전 올리기
1. 릴리스가 **2주 이상** 지난 것만 쓴다(사고가 나면 보통 며칠 안에 알려진다). 릴리스 노트와 보안 권고를 본다.
2. 위 명령으로 SHA·다이제스트를 얻고 릴리스 페이지의 커밋과 같은지 본다.
3. 워크플로와 이 표를 같은 PR 에서 고친다. 버전 올리기는 기능 변경과 섞지 않는다.

## 지키는 것 (`.github/check-workflows.sh` 가 확인)

- 액션은 SHA 40자 + `# vX.Y.Z` 주석, `*_IMAGE` 는 다이제스트.
- `secrets.*` 는 `GITHUB_TOKEN` 만. KIS 키·DB 계정·Slack 웹훅이 필요한 단계가 없다(시험은 Testcontainers·합성값, 절대 규칙 2). `pull_request_target` 을 쓰지 않는다.
- 파일마다 맨 위 `permissions:`(기본 `contents: read`). 쓰기 권한은 필요한 잡에만 준다(release 의 `image`·`tag-pr`).
- `.trivyignore` 예외는 `ID exp:YYYY-MM-DD` 형식(만료일 필수).

## Trivy 예외 더하기

고칠 수 없는(베이스 이미지 패치 대기 등) HIGH·CRITICAL 이 있을 때만 `.trivyignore` 에 한 줄씩 더한다. 바로 위 주석에 사유와 다시 볼 날을 적고, 만료일(`exp:`)을 반드시 둔다. 만료일이 지나면 예외가 풀려 CI 가 다시 실패한다. `--ignore-unfixed` 라서 고친 판이 없는 취약점은 처음부터 세지 않는다.

### 첫 실행 결과와 조치 (2026-12-03, PR #28)
- 처음 CI 의 Trivy 가 collector·risk 이미지에서 각각 43건(HIGH 34, CRITICAL 9)을 찾았다. OS(ubuntu) 계층은 0건이었고, 모두 app.jar 안의 Spring Boot 3.3.5 의존성(tomcat 10.1.31, jackson 2.17.2, spring 6.1, postgresql 42.7.4 등)에서 나왔다.
- 사용자 결정에 따라 Boot 를 3.5.16(3.x 마지막 판)으로 올렸다. 그 판에도 남는 것은 루트 `build.gradle` 에서 고친 패치판으로 덮어썼다(tomcat 10.1.62, jackson 2.21.8, postgresql 42.7.14).
- Boot 3.5 부터 OkHttp 버전을 관리하지 않아, 원래 쓰던 4.12.0 을 BOM 으로 적었다.
- 그 뒤에도 spring-webmvc CRITICAL 2건이 남았다. CVE-2026-47884(XsltView)와 CVE-2026-47890(SSE 스트림)이고, 우리는 둘 다 쓰지 않는다. 고친 판이 Spring Framework 7(Boot 4)에만 있어 `.trivyignore` 에 만료일 2027-01-31 로 두었다. Boot 4 로 옮길 때 지운다.
- 2026-12-11 OS 계층에서 처음 실패했다: glibc CVE-2026-136270(HIGH, `libc-bin`·`libc6`·`libc-gconv-modules-extra`·`locales` 4건). Ubuntu 는 2.43-2ubuntu2.8 로 고쳤는데 `eclipse-temurin:17-jre` 가 아직 2.43-2ubuntu2.7 이라 main 기준 모든 PR 이 막혔다. 고칠 방법이 있으므로 예외로 미루지 않고, 두 Dockerfile 의 실행 단계에서 `apt-get upgrade`(새 패키지 설치 없음)로 OS 패치를 받게 했다(사용자 결정). 그래서 같은 커밋이라도 빌드한 날에 따라 OS 패키지가 다를 수 있다. 이미지에 적힌 커밋 SHA 와 Trivy 결과로 추적한다.
  - 처음에는 47884 만 예외로 넣어서 47890 이 남았고, 47890 만 넣었더니 47884 가 다시 나왔다(두 실행 모두 1건). 그래서 남은 것은 이 두 건뿐이다. 예외를 넣기 전에 예외 없이 돌린 전체 목록(`--format json`)에서 ID 를 모두 확인한다.
- 같은 날 gradle 잡과 이미지 빌드 안의 Gradle 이 Maven Central 의 429(요청 제한)로 여러 번 실패했다. 재시도(3회, 3분)로도 풀리지 않을 만큼 오래 막혀서, CI 에서만 **Google 이 운영하는 Maven Central 미러**(`maven-central.storage-download.googleapis.com/maven2`)를 먼저 보게 했다(`.github/ci-init.gradle`). 미러에 없는 것만 원래 저장소에서 받는다. 같은 파일이라 체크섬이 같다(spring-core 6.2.19 jar sha1 대조). PC 에서 `--refresh-dependencies` 로 받아 보니 413건이 모두 미러에서 왔다. 이미지 빌드에는 `--build-arg GRADLE_ARGS="-I .github/ci-init.gradle"` 로 넘긴다(Dockerfile 기본값은 비어 있어 PC 빌드는 그대로). 그래도 429 가 나면 `.github/retry-on-429.sh` 가 최대 3회 다시 시도한다. 시험이 실패한 경우에는 다시 시도하지 않는다. setup-gradle 캐시는 main 에서만 저장되므로, 병합 뒤에는 PR 실행이 캐시를 읽어 내려받는 양이 줄어든다.

## gitleaks 가 찾았을 때

1. 값이 진짜 비밀이면 **먼저 그 키를 폐기·재발급**한다(공개 저장소라 이력에 남은 값은 이미 새었다고 본다). 그다음 커밋을 고친다.
2. 합성값·예시라 잘못 잡힌 것이면 지문(fingerprint)만 `.gitleaksignore` 에 한 줄 더하고 사유를 커밋 메시지에 적는다. 값은 어디에도 옮겨 적지 않는다. 이력을 고치는 force-push 는 하지 않는다.
3. 2026-12-03 처음 돌렸을 때(로컬, main 16e1f5e 의 이력 131개 커밋) 발견 0건이라 `.gitleaksignore` 는 없었다.
4. 2026-12-11 PR #35(응답기)의 첫 커밋 27c2b24 에서 2건: 가림 시험의 합성값(`token=…`, `KIS_APP_SECRET=…`)이 엔트로피 기준을 넘었다. 진짜 값이 아니므로 지문만 `.gitleaksignore` 에 두고, 다음 커밋에서 값을 기존 시험처럼 `FAKE…` 꼴(엔트로피가 낮은 값)로 바꿨다. 합성값은 처음부터 `FAKE…` 꼴로 쓴다.

### 합성값 예방: `FAKE` 표시 (2026-12-11 추가)

PR #35 의 가림 시험이 넣은 합성값(무작위처럼 보이는 12글자)이 `generic-api-key` 로 2건 잡혔다. 한 번 커밋되면 PR 검사 범위(`base..head`)에 계속 남아, 값을 고친 커밋을 더해도 위 2번(지문 등록)을 해야 한다.
같은 일이 세션마다 반복되지 않게 다음 둘을 두었다(사용자 결정 2026-12-11, A+B).

- **`.gitleaks.toml`**: 기본 규칙을 그대로 쓰고(`useDefault`), 찾은 값(`secret`) 안에 대문자 `FAKE` 가 있으면 예외로 둔다. 시험 폴더 전체를 예외로 두지 않는다(진짜 키를 시험에 붙여 넣으면 여전히 잡혀야 한다). CI 는 저장소 루트의 이 파일을 스스로 읽으므로 워크플로는 바꾸지 않았다.
- **CLAUDE.md 절대 규칙 3**: 비밀값 모양의 합성값에는 `FAKE` 를 넣는다. 모든 세션이 시작할 때 읽는다.

검증용 예시(이 PR 의 CI `secrets` 가 통과하면 예외가 동작한다는 뜻이다. `FAKE` 를 빼면 기본 규칙에 잡히는 모양이다): `api_token=FAKEq7Lm2Xv9Rk4Zt8Wp`

로컬에서 커밋 전에 gitleaks 를 돌리는 것(실행 파일 설치)은 하지 않기로 했다(사용자 2026-12-11). 처음 잡히는 곳은 CI 다.

## main 병합 조건 (사용자 설정)

GitHub 저장소 Settings → Rules → Rulesets → `protect-main-branch` → **Require status checks to pass** → `ci` 를 더한다. 잡을 더하거나 바꿔도 `ci` 잡이 모두 모으므로 이 설정은 그대로 둔다.

## 리눅스에서 처음 도는 스크립트

검사 스크립트는 PC 의 Git Bash 에서만 돌았다. CI 에서 처음 깨지면 스크립트를 고치고(검사 내용은 줄이지 않는다) PC Git Bash 에서도 다시 통과하는지 본다. `check-dashboards.sh`·`check-logging.sh` 는 실행 권한이 없는 채로 커밋돼 있어 `bash <파일>` 로 부른다.
