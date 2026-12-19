# 새 환경 설치 시험

2026-12-19 작성(U9). 처음 보는 환경에서 문서만 보고 설치되는지 확인한다. 걸린 시간과 막힌 곳을 아래 양식에 적고, README 를 고친다. **실제 KIS 키를 넣지 않는다.** 시세는 모두 합성이다.

- **1단계**: README '빠른 시작'만 보고 `./gradlew test` + 시뮬레이터 + DB + risk API 까지.
- **2단계**: k3d(PC 안의 작은 쿠버네티스) + Helm 차트를 **되는 데까지**. collector 는 KIS 키가 필요해 여기서 멈추는 것이 정상이다.

## Codespaces 사용량 (2026-12-19 GitHub 문서 확인)

| 항목 | 값 | 출처 |
|---|---|---|
| 무료 사용량(개인 Free) | 월 120 코어시간, 저장 15GB-월 | [Codespaces 요금](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces) |
| 무료 사용량(Pro) | 월 180 코어시간, 저장 20GB-월 | 같은 곳 |
| 코어시간 계산 | 켜 둔 시간 × 코어 수. 2코어 1시간 = 2 코어시간 | 같은 곳 |
| 무료분을 다 쓰면 | 결제 수단이 없으면 막힌다 | 같은 곳 |
| 기계 크기 | 2코어·8GB·32GB 부터 32코어·128GB·128GB 까지 | [Codespaces 개요](https://docs.github.com/codespaces/overview) |

- 2코어면 Free 로 월 약 60시간(120 ÷ 2), 4코어면 약 30시간이다.
- 이 저장소의 `.devcontainer` 는 기본 이미지가 아닌 Java 이미지를 쓴다. 그 이미지는 저장 용량에 잡힌다(같은 요금 문서). **시험이 끝나면 Codespace 를 지운다.**
- 2코어(8GB)로 2단계까지 된다(2026-12-19 확인, [기록](ops-log/2026-12-19-u9-codespaces-install.md)). 느리거나 메모리가 모자라면 4코어로 바꾸고 기록한다.

## 도구와 최소 버전

`./scripts/check-env.sh`(1단계), `./scripts/check-env.sh --stage 2`(2단계). Windows PowerShell 은 `.\scripts\check-env.ps1 [-Stage 2]`.

| 도구 | 기준 | 근거 |
|---|---|---|
| JDK(`javac`) | 17 이상, 24 이하 | 17: 모듈의 `options.release = 17`. 24: Gradle 8.14.3 을 Java 25 로 실행할 수 없다([Gradle 호환표](https://docs.gradle.org/current/userguide/compatibility.html), 25 는 Gradle 9.1.0 부터) |
| Docker Compose | 2.1.1 이상 | 빠른 시작의 `up --wait` 가 2.1.1 에서 생겼다([릴리스 노트](https://github.com/docker/compose/releases/tag/v2.1.1)) |
| Docker Engine | 28.3.2 보다 낮으면 경고 | 최소 버전의 근거 없음. 이 저장소를 확인한 판 |
| Git, openssl, curl, bash | 있으면 됨 | 버전 조건 근거 없음 |
| kubectl | 1.31 ~ 1.33 | 클러스터가 k3s 1.32 이고 kubectl 은 ±1 마이너까지 지원([버전 차이 정책](https://kubernetes.io/releases/version-skew-policy/)) |
| helm | 3.0 이상(4.3.2 미만은 경고) | 차트가 `apiVersion: v2`(Helm 3·4). CI 와 PC 는 4.3.2 |
| k3d | 5.9.0 미만은 경고 | 최소 버전의 근거 없음. PC 에서 확인한 판 |

---

## 기록 양식 (복사해서 쓴다)

채운 것은 `docs/ops-log/날짜-…` 파일로 남긴다. 지난 기록: [2026-12-19](ops-log/2026-12-19-u9-codespaces-install.md).

- 날짜:
- 환경: Codespaces / 그 밖(   ) · 기계 크기:
- 저장소 커밋:
- `check-env` 결과(WARN·FAIL·MISSING 줄만):

### 1단계 — README '빠른 시작'만 본다

| 순서 | 한 일 | 시작 | 끝 | 결과(성공/실패) | 막힌 곳·오류 첫 줄 |
|---|---|---|---|---|---|
| 0 | Codespace 만들기(Code → Codespaces → Create) | | | | |
| 1 | `./gradlew test` (건너뛴 시험 수도 적는다) | | | | |
| 2 | `.env` 만들기 | | | | |
| 3 | `docker compose --profile app --profile sim up -d --build --wait` | | | | |
| 4 | `curl .../basis`, `.../simulate` | | | | |
| 5 | 끄기 | | | | |

- 1단계 총 시간:
- README 에서 고칠 문장:

### 2단계 — k3d + Helm, 되는 데까지

1단계 컨테이너를 내린 뒤(`docker compose --profile app --profile sim down`) 차례로 한다.

```bash
bash .devcontainer/install-k8s-tools.sh
./scripts/check-env.sh --stage 2
./deploy/k3d/up.sh                       # 클러스터
./deploy/helm/check.sh                   # 차트 검사
kubectl --context k3d-margin-watch create namespace margin-watch
# postgres 비밀번호는 무작위로 만들어 바로 Secret 에 넣는다(화면·파일에 남기지 않는다)
printf 'POSTGRES_USER=margin\nPOSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 16)" \
  | kubectl --context k3d-margin-watch -n margin-watch create secret generic postgres-credentials --from-env-file=/dev/stdin
helm install postgres deploy/helm/postgres --kube-context k3d-margin-watch -n margin-watch --wait
# GHCR 의 공개 이미지(amd64)를 쓴다. 빌드하지 않는다
helm install risk deploy/helm/risk -f deploy/gitops/values/risk.yaml --set source=SIMULATOR \
  --kube-context k3d-margin-watch -n margin-watch --wait
kubectl --context k3d-margin-watch -n margin-watch port-forward svc/risk 8082:8082
# 다른 터미널: curl http://127.0.0.1:8082/actuator/health
./deploy/k3d/down.sh                     # 끝나면 지운다
```

risk 상태는 `UP` 이다(2026-12-19 확인). `/api/risk/basis` 는 실패할 것으로 예상한다(확인하지 않았다). 표(스키마)는 collector 가 시작할 때 만드는데, 클러스터의 collector 는 KIS 키가 있어야 해서 띄우지 않기 때문이다.

| 순서 | 한 일 | 시작 | 끝 | 결과 | 막힌 곳·오류 첫 줄 |
|---|---|---|---|---|---|
| 1 | 도구 설치와 점검 | | | | |
| 2 | 클러스터 만들기 | | | | |
| 3 | 차트 검사 | | | | |
| 4 | postgres 설치 | | | | |
| 5 | risk 설치와 상태 확인 | | | | |
| 6 | 지우기 | | | | |

- 2단계 총 시간:
- 어디까지 됐나:
- 사용한 코어시간(Settings → Billing 에서):

## 막히면

- Codespaces 무료 사용량이 모자라면 PC 에 새 사용자 계정을 만들어 1단계를 한다.
- 오류는 첫 20줄을 붙여 둔다. 키·비밀번호가 보이면 가린다.
