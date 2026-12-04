# Argo CD 로 배포하기 (런북)

2026-12-04 추가(U3 PR-C). main 의 차트와 값이 클러스터의 기준이 된다. Argo CD 는 **장이 닫힌 시간에만** 반영하고, **collector 는 사람이 누를 때만** 다시 뜬다.

```
코드 병합 → release(이미지·Trivy·GHCR) → 태그 PR → 사람이 병합(배포 승인)
  → Argo CD 가 main 을 읽음(약 3분마다) → 창 안이면 반영: risk 등 6개 자동, collector 는 OutOfSync 로 표시만
```

## 무엇이 어디 있나

| 파일 | 내용 |
|---|---|
| `deploy/argocd/install.sh` | Argo CD v3.4.16 core 설치(커밋 SHA·sha256 고정, 메모리 한도, ApplicationSet 컨트롤러 0개). `--uninstall` |
| `deploy/argocd/project.yaml` | AppProject `margin-watch`: 이 저장소 → `margin-watch`·`monitoring` 만, 클러스터 자원·Secret 금지, 동기화 창 |
| `deploy/argocd/apps/*.yaml` | Application 7개(차트마다 하나, 이름·releaseName 은 helm 릴리스와 같다). finalizer 없음 |
| `deploy/argocd/values/` | 차트 기본값에 더하는 운영 값(2026-12-04 helm 릴리스 값을 옮김). 이미지 값은 여기 두지 않는다 |
| `deploy/gitops/values/` | 이미지 저장소·태그. **태그 PR 만 바꾼다**([ci.md](ci.md) 'release') |
| `deploy/argocd/apply-apps.sh` | project 와 Application 적용. `--manual` 은 자동 동기화를 뺀 채 적용 |
| `deploy/argocd/diff.sh <앱>` | Argo CD 와 같은 값으로 렌더링해 지금 클러스터와 비교(읽기만) |
| `deploy/argocd/sync.sh <앱>` | 수동 동기화. 창 밖이면 거절. 창에 막힌 operation 은 지운다 |
| `deploy/argocd/check.sh`, `test-check.sh` | 파일 검사와 그 시험. CI `charts` 잡이 부른다 |

## 동기화 창 (한국 시간)

| | 월 | 화~금 | 토 | 일 |
|---|---|---|---|---|
| 열림 | 00:00~08:30, 16:05~17:45 | 06:15~08:30, 16:05~17:45 | 06:15~ | 종일 |

- 막는 창: 평일 08:30~16:05(주간장과 16:00 일봉), 평일 17:45~다음 날 06:15(야간장). 자동·수동 동기화를 모두 막는다(`manualSync` 없음).
- 휴장 평일도 막는다(단순하게). 특수 개장일(수능일 등)은 장이 1시간 밀려 16:05 창이 장중과 겹친다. **그날은 태그 PR 을 병합하지 않는다.**
- 창 판단은 `deploy/argocd/window.sh` 와 `project.yaml` 이 같다(`test-check.sh` 가 시각별로 확인).

## 처음 설치와 인수 (S7·S8, 한 번)

평일 16:05~17:45, **16:00 일봉 성공 확인 뒤**, 사용자 승인 뒤. 12/9~12/10 은 하지 않는다. 17:45 이후에는 collector 를 재시작하지 않는다.

1. 선행: main 체크아웃이 최신인지(`git -C futures-risk-ops log -1 origin/main`), PC 여유 메모리 4GB 이상, 일봉 성공(`collector_daily_close_last_success_timestamp_seconds` 가 오늘 16:00 대).
2. `./deploy/argocd/install.sh` → 파드 Running, `kubectl top pod -n argocd` 합계 800MiB 이하(넘으면 `--uninstall`, 사용자에게 알림).
3. `./deploy/argocd/diff.sh <앱>` 을 7개 모두. 2026-12-04 미리 본 결과: postgres·pg-backup·ops-agent-rbac·margin-watch-rules 차이 없음, dashboards 는 설명 한 줄, risk·collector 는 이미지(GHCR)와 pullPolicy 만. **postgres·pg-backup·PVC 에 spec 차이가 생기면 그 앱은 넘기지 않는다.**
4. `./deploy/argocd/apply-apps.sh --manual` (자동 동기화 없이 넘겨받기).
5. 차이 없는 앱부터 `./deploy/argocd/sync.sh <앱>`: postgres → pg-backup → ops-agent-rbac → margin-watch-rules → margin-watch-dashboards → risk. 파드가 다시 뜨지 않아야 한다(risk 만 이미지 때문에 한 번 다시 뜬다).
6. 마지막에 `./deploy/argocd/sync.sh collector`. 이미지가 GHCR 로 바뀌어 **한 번 다시 뜬다**(Recreate). 공백 시작·끝 시각을 기록하고, 다시 붙은 뒤 체결 수신을 본다.
7. `./deploy/argocd/apply-apps.sh` (파일 그대로: collector 를 뺀 6개 자동 반영).
8. 기록: `docs/ops-log/<날짜>-u3-argocd.md`(시각, 메모리, diff 요약, collector 공백. 키·계좌·시세 값 없음).

17:45 까지 끝나지 않으면: `kubectl -n argocd delete application <앱>` 으로 넘겨받은 것만 지운다(finalizer 가 없어 자원은 남는다). helm 상태로 돌아간다.

## 평소 배포

1. 앱 코드 PR 병합 → release 가 태그 PR 을 연다.
2. 태그 PR 화면에서 **Approve and run workflows** → `ci` 녹색 → 병합. 하루 1회 이하(collector 접근 토큰), 특수 개장일에는 병합하지 않는다.
3. 창 안에서 risk 등은 저절로 반영된다(약 3분). collector 는 `kubectl -n argocd get application collector` 가 `OutOfSync` 로 보인다 → 창 안에서 `./deploy/argocd/sync.sh collector`.
4. 차트·`deploy/argocd/values/` 를 바꾼 PR 도 병합하면 같은 방식으로 반영된다. `deploy/argocd/apps/`·`project.yaml` 을 바꾸면 창 안에서 `./deploy/argocd/apply-apps.sh` 를 다시 돌린다(App-of-apps 없음).

## 되돌리기

- **기본**: 문제가 된 태그 PR(또는 차트 변경 PR)을 `git revert` 하는 PR → 병합 → 창 안에서 자동 반영(collector 는 `sync.sh`).
- **급할 때(창 안)**: 자동 반영이 다시 덮어쓰지 않게 그 앱의 자동 동기화를 먼저 끈다(`kubectl -n argocd patch application <앱> --type merge -p '{"spec":{"syncPolicy":null}}'`) → 옛 태그로 되돌리는 PR 을 준비 → 병합 뒤 `apply-apps.sh` 로 원래대로.
- **Argo CD 자체가 문제일 때**: `./deploy/argocd/install.sh --uninstall`. 앱은 그대로 돌고, 다시 helm 으로 관리할 수 있다(아래 주의).

## 하지 않는 것

- **helm 으로 직접 `upgrade` 하지 않는다.** Argo CD 와 helm 두 주인이 생겨 서로 덮어쓴다. 남아 있는 helm 릴리스 기록(`helm list`)은 Argo CD 를 지운 뒤 되돌아갈 때만 쓴다.
- `deploy/gitops/values/` 의 태그를 손으로 고치지 않는다(태그 PR 만).
- prune·selfHeal 을 켜지 않는다(PVC 나 손으로 만든 자원을 지우지 않게, `check.sh` 가 막는다).
- 클러스터에 GitHub 토큰을 두지 않는다. 저장소와 GHCR 패키지는 공개라 Argo CD 는 자격 없이 읽는다.

## PC 절전·재부팅 때

- PC 가 꺼져 있으면 Argo CD 도 멈춘다. 켜진 뒤 창 안이면 그때 반영하고, 창 밖이면 다음 창까지 기다린다.
- `sync.sh` 를 창 밖에서 쓰면 거절한다. `--try-in-window` 는 S10(장중 거절 확인) 시험용이다.

## 확인한 것 (2026-12-04, [ops-log](ops-log/2026-12-04-u3-argocd.md))

- 차트 밖 `fileParameters`(세션 캘린더)를 읽는다. ServiceMonitor 도 렌더링된다(Argo CD 가 클러스터 API 목록을 넘긴다).
- 넘겨받을 때 파드가 다시 뜨지 않는다(추적은 주석).
- 창에 막힌 수동 operation 은 컨트롤러가 남겨 둔다(phase Running). `sync.sh` 가 지운다.
- 공개 GHCR 이미지를 자격 없이 받는다. collector 전환 공백 약 25초.
- 클러스터의 창을 잠시 빼야 할 때(사용자 결정이 있을 때만): `--patch-file` 로 `{"spec":{"syncWindows":null}}` 를 적용하고, 끝나면 `kubectl apply -f deploy/argocd/project.yaml` 로 되살린다. PowerShell 의 `-p '{...}'` 는 따옴표가 깨진다.

## 확인하지 못한 것 (가정)

- `timeZone: Asia/Seoul` 이 그대로 적용되는지. 12/4 18:37 의 거절은 한국 시간(야간 창)으로도 UTC(주간 창)로도 막히는 시각이라 구분되지 않았다. 화~금 06:15~08:30 이나 평일 16:05~17:45 에 동기화가 되면 한국 시간으로 적용된 것이다.
- 태그 PR 병합에서 클러스터 반영까지 걸리는 시간과 'risk 만 다시 뜨고 collector 는 OutOfSync 로만 보임'(S9-2). 다음 실제 태그 PR 때 본다.
