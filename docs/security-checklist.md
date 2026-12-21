# 보안·비용 점검표 (v0.1.0)

2026-12-21 작성(U10, 백업 행은 16:51 에 고침). 항목마다 **확인 명령**(읽기만 하는 것)과 **오늘 결과**를 적었다. 결과만 적고 값(키·토큰·시세)은 적지 않았다. 점검한 때는 2026-12-21 오전이다. 이 표는 태그를 달 때 한 번 더 같은 명령으로 확인한다.

읽는 법: **통과**는 기준에 맞았다는 뜻이고, **주의**는 기준에는 맞지만 알아 둘 것이 있다는 뜻이며, **미통과**는 태그 전에 고치거나 이유를 적어야 한다는 뜻이다.

## 1. 시크릿(키·토큰·비밀번호)

| 확인 | 명령 | 오늘 결과 | 판정 |
|---|---|---|---|
| `.env` 를 Git 이 추적하지 않는다 | `git ls-files \| grep -E '(^\|/)\.env$'` | 없음 | 통과 |
| 이력 전체에 비밀값이 없다 | main 의 최신 `ci` 의 `secrets` 잡(gitleaks, 전체 이력) | success(커밋 `19d113b`) | 통과 |
| 합성 비밀값은 `FAKE` 를 포함한다 | `.gitleaks.toml` 예외가 `FAKE` 만이다([ci.md](ci.md)) | 예외 키워드를 더하지 않음 | 통과 |
| KIS 앱키 교체 | 사용자가 장이 닫힌 시간에 직접 한다(사용자 결정 2026-12-19) | **하지 않았다.** 교체와 수집 공백 측정은 남았다 | 주의 |

## 2. 이미지(컨테이너 취약점)

| 확인 | 명령 | 오늘 결과 | 판정 |
|---|---|---|---|
| HIGH·CRITICAL 이 없다 | main 의 최신 `ci` 의 `images (collector)`, `images (risk)` 잡(Trivy) | 둘 다 success | 통과 |
| 예외는 만료일이 있다 | `.trivyignore` | 2건(CVE-2026-47884, CVE-2026-47890), 만료 2027-01-31. 사유: 고친 판이 Boot 4 에만 있고 해당 기능(XSLT 뷰)을 쓰지 않음 | 주의(만료 40일 전) |
| 이미지 태그가 커밋 SHA 다(`latest` 없음) | `deploy/gitops/values/*.yaml` | 커밋 SHA 40자 | 통과 |

## 3. RBAC(쿠버네티스 권한)

`kubectl auth can-i` 는 권한을 묻기만 하고 바꾸지 않는다. 읽기 계정은 `ops-agent-reader`, 쓰기 계정은 `ops-agent-operator`(`margin-watch` 네임스페이스)다.

| 계정 | 질문 | 오늘 결과 | 기대 | 판정 |
|---|---|---|---|---|
| reader | pods 읽기 | yes | yes | 통과 |
| reader | secrets 읽기 | **no** | no | 통과 |
| reader | pods 삭제 | no | no | 통과 |
| reader | `kube-system` 의 pods 읽기 | no | no | 통과 |
| operator | pods 삭제 | no | no | 통과 |
| operator | secrets 읽기 | no | no | 통과 |
| operator | `deployment/collector`·`deployment/risk` 수정 | yes, yes | yes | 통과 |
| operator | `deployment/postgres` 수정 | no | no | 통과 |
| operator | `deployments/scale` 수정 | collector yes, risk no | collector 만 | 통과 |
| operator | 다른 네임스페이스(`monitoring`)에서 수정 | no | no | 통과 |

명령 모양: `kubectl --context k3d-margin-watch --as=system:serviceaccount:margin-watch:<계정> -n margin-watch auth can-i <동사> <자원>`.

## 4. MCP 허용 범위(AI 가 쓰는 도구)

| 확인 | 명령 | 오늘 결과 | 판정 |
|---|---|---|---|
| 서버 3개, 도구 7개(쓰기 도구 없음) | `grep -c '@server.tool' ops-agent/ops_agent/*_server.py` | prometheus 2, loki 1, k8s 4 = 7 | 통과 |
| 서버가 실제로 응답한다 | `./ops-agent/smoke.sh` | 종료 코드 0, `OK: smoke passed` | 통과 |
| 읽기는 Secret 에 닿지 않는다 | 위 3번 reader 의 secrets = no | no | 통과 |

주의: 경계는 MCP 도구만 막는다. 같은 세션의 Bash 는 관리자 kubectl 을 쓸 수 있다([open-items](history/open-items.md) 'ops-agent(읽기 전용 MCP)의 한계').

## 5. 감사 로그(AI 가 제안하고 사람이 승인한 조치의 기록)

| 확인 | 명령 | 오늘 결과 | 판정 |
|---|---|---|---|
| 해시 체인이 이어진다 | `cd ops-agent && uv run --frozen python -m ops_agent.actions verify-audit --check-approvals` | 점검 오전 OK: 102줄, 실행 8건. 16:47 확인 뒤 OK: 109줄, 마지막 #109, 실행 9건, **유효한 승인 없는 실행 0** | 통과 |

## 6. 백업

| 확인 | 명령 | 오늘 결과 | 판정 |
|---|---|---|---|
| 클러스터 안 백업이 도는가 | `kubectl -n margin-watch get cronjob pg-backup` | 점검 오전: 마지막 성공 2026-12-19 13:29 KST, 12/20·12/21 06:30 백업 없음. **16:51 에 12/21 06:30 예약 Job 이 10시간 21분 늦게 돌아 성공**했고(Job 의 예약 시각 표시로 확인), 같은 때 일회성 Job 도 돌려 백업이 2개 생겼다(각 38,081,925바이트, 5초). 12/20 은 클러스터가 꺼져 있었다. 늦은 이유는 절전으로 CronJob 타이머가 밀리는 알려진 문제가 후보다([open-items](history/open-items.md)), 확인하지 않았다 | 통과(주의: 예약이 10시간 늦음) |
| PC 로 복사됐는가 | PC 백업 폴더의 `pull-backups.log` | 점검 오전: 마지막 복사는 12/19 13:29 의 백업이고 12/20 16:15 복사는 클러스터가 꺼져 있어 실패했다. **16:51 에 새 백업 2개를 복사, 둘 다 sha256 일치** | 통과 |
| 복원해 본 적이 있다 | [ops-log 11-30 백업](ops-log/2026-11-30-u1-backup.md) | 복원 33초, 두 번째 29초 | 통과 |

태그 직전에 새 백업이 PC 에 있어야 한다([release-checklist](release-checklist.md) 7절). 2026-12-21 16:51 에 만들어 복사했다.

## 7. 로그 보존

| 확인 | 명령 | 오늘 결과 | 판정 |
|---|---|---|---|
| Loki 보존 72시간, 삭제가 켜져 있다 | `deploy/monitoring/loki-values.yaml` 의 `retention_period`, `retention_enabled` | 72h, true | 통과 |
| 실제로 지워진다 | 2026-12-19 확인([open-items](history/open-items.md) '해소됨') | 72시간 넘은 로그가 없음 | 통과(이번에는 다시 확인하지 않음) |
| Prometheus 보존 | `kube-prometheus-stack-values.yaml` | 7일, 8GB | 통과 |

## 8. 비용

| 항목 | 값 | 근거 |
|---|---|---|
| 클라우드 요금 | **0원** | 모든 구성이 사용자 PC 의 k3d 에서 돈다([adr/0001-local-cluster.md](adr/0001-local-cluster.md)) |
| 전기·PC 자원 | 근거 없음 | 재지 않았다 |
| AI 조사(Claude 구독) | 근거 없음 | 구독 요금은 사용자별로 다르다. 응답기 상한은 시간당 4건·하루 10건 |
| AWS 에 올릴 때 월 비용 | **추정하지 않았다** | Terraform 은 배포 플랫폼이 정해진 뒤에 한다(사용자 결정 2026-12-19, [roadmap.md](roadmap.md)). 계산기를 돌릴 구성이 아직 없다 |
| 배포 서버(OCI ARM 무료 서버) | 미정 | 아직 배정 전이다([release-checklist](release-checklist.md) 5절) |

## 요약

- 통과: 시크릿, 이미지, RBAC(10개 질문 모두), MCP, 감사 로그, 백업, 로그 보존.
- 주의: KIS 앱키 교체를 하지 않았다, `.trivyignore` 예외 2건이 2027-01-31 에 만료된다, 06:30 예약 백업이 12/21 에는 10시간 늦게 돌았다.
- 백업: 처음에는 미통과(12/19 이후 새 백업 없음)였으나 16:51 에 새 백업 2개를 만들어 PC 로 복사해 통과로 고쳤다.
