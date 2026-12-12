# 2026-12-12 (토) U4 응답기 배선·시험 (S5·S6·S8·S9)

PR-B(#39) 병합 뒤 클러스터에 반영하고, 예약 작업으로 응답기를 켜서 시험 알람으로 끝에서 끝까지 확인했다. 토요일이라 장이 없고 Argo CD 창은 열려 있었다.
사용자가 "다 진행해"로 태그 PR #38 병합(배포), 예약 작업 등록, 시험 알람 발사를 승인했다. 시각은 모두 KST, 로컬 시계. 키·계좌·웹훅·시세 값은 적지 않는다.

## 클러스터 켜기 (09:42~09:57)
| 시각 | 일 |
|---|---|
| 09:42 | Docker Desktop 시작(12/6 부터 꺼 둠) |
| 09:45:04 | `k3d cluster start margin-watch` 실패: serverlb 가 `127.0.0.1:6550` 을 열지 못함(`bind: An attempt was made to access a socket in a way forbidden by its access permissions`). `netsh int ipv4 show excludedportrange protocol=tcp` 에 6473~6572 가 동적 예약으로 잡혀 있었다(Hyper-V/WinNAT) |
| ~09:47 | 사용자가 관리자 PowerShell 에서 `net stop winnat` / `net start winnat` |
| 09:47:27 | `k3d cluster start margin-watch` 성공. 6550 이 예약 범위에서 빠졌다 |
| 09:45:24·09:45:34 | 놓친 06:30 백업이 돌았다. 첫 파드는 `could not translate host name "postgres"`(클러스터가 막 떠 DNS 준비 전)로 실패, 재시도 파드가 성공(4초) |

수집 공백: 토요일이라 장중 공백 없음. 클러스터는 12/6 부터 꺼져 있었다(사용자가 일부러 끔).

## 태그 PR #38 배포 (U3 S9-2 확인)
- 09:4x #38(이미지 7118f2b, collector·risk OS 패치) 의 `ci` 를 승인 API 로 돌림(봇 PR 이라 `action_required`) → 녹색 → 09:45:41 병합(a8665f5).
- 클러스터가 꺼져 있던 동안 병합했으므로 '병합 → 반영 시간'은 깨끗한 측정이 아니다: 클러스터가 뜬 09:47:27 뒤 **ops-agent-rbac 09:47:46, risk 09:50:03 자동 동기화**(`initiatedBy.automated=true`, revision a8665f5).
- **risk 만 다시 뜨고 collector 는 `OutOfSync` 로만 보였다**(U3 S9-2 확인됨).
- 09:57:06 `deploy/argocd/sync.sh collector` → 09:57:14 새 collector(…collector:7118f2b…) 시작, 09:57:24 Healthy, `session gate closed`(다음 세션 12/14 08:45). 장 밖이라 수집 공백 없음.
- `timeZone: Asia/Seoul` 확인(U3 남은 확인 2)은 주말이라 구분되지 않았다(그대로 남김).

## S5 권한 반영
- `ops-agent-rbac` Synced(09:47:46 자동, a8665f5).
- `auth can-i --as=…ops-agent-reader -n monitoring … services/kube-prometheus-stack-alertmanager:9093 --subresource=proxy`: get **yes**, create **no**, delete **no**.
- `./ops-agent/smoke.sh --rbac-only`: 통과(새 3행 포함).

## S6 폴링
- 09:56:59 `python -m ops_agent.responder --once --dry-run`: 대상 알람 0, 0.1초.

## 예약 작업 (S9)
- 09:57 `register-responder-task.ps1 -WhatIf` → 등록(원 체크아웃) → `Start-ScheduledTask` → 09:57:41 `responder started: model=sonnet claude=2.1.346 poll=15s alerts=8`.
- 응답기 가상환경은 미리 만들어 둠(`%LOCALAPPDATA%\margin-watch\responder\venv`, `uv sync --frozen`).
- 상주 메모리: uv 20MB + python 4MB + python 28MB(10:22). PC 여유 메모리 11.8GB.
- **재시작 뒤 다시 조사하지 않음**: 10:11:19 세 번째 시험 보고 게시 직후 Stop/Start → 10:11:26 새 응답기가 울리는 중인 알람(10:12:43 까지)을 보고도 새 조사 0(기록 3건 그대로). 상태 파일로 막혔다.
- **발견: `Stop-ScheduledTask` 는 래퍼(powershell)만 끝낸다.** 그 밑의 uv → python 이 남아 재시작 뒤 응답기가 둘 돌았다(09:57 것과 10:11 것). 10:1x 에 옛 트리(uv 8316)를 `taskkill /T /F` 로 끝냈다. 이 PR 에서 래퍼가 띄우기 직전 같은 기록 폴더의 이전 응답기를 끝내게 하고, 등록 스크립트에 `-Stop` 을 더했다(시험 9개).

## S8 시험 알람 (`drill-alerts.sh --send --only`)
채널은 사용자 본인이 본다(승인 때 알림). 판정 기준: 첫 보고(알람 시작 → AI 보고 게시) 120초 이하, 스키마 통과, 근거 대조 통과, 런북 = 알람 이름.

| # | 알람 | 보냄 | 응답기가 봄 | 조사 끝(걸린 시간, 턴, 도구) | 게시 | 첫 보고 | 근거 버림 | 해소 확인 |
|---|---|---|---|---|---|---|---|---|
| 1 | CollectorNoTradeInSession | 09:58:03 | 09:58:12 | 09:58:27 (15.1초, 6, 4) | 10:00:38 | **약 155초(무효, 아래)** | 0 | 10:03:38 +2 |
| 2 | PodRestartingRepeatedly | 10:04:49 | 10:04:54 | 10:05:06 (11.6초, 5, 3) | 10:05:24 | **35.3초** | 0 | 10:10:24 +2 |
| 3 | DbConnectionsHigh | 10:10:43 | 10:10:55 | 10:11:07 (11.8초, 6, 4) | 10:11:18 | **35.3초** | 0 | 10:16:18 +2 |
| 1′ | CollectorNoTradeInSession(다시) | 10:16:32 | 10:16:42 | 10:16:53 (10.7초, 6, 4) | 10:17:07 | **35.5초** | 0 | 10:22:06 +2 |

- 모두 `status=ok`, 스키마 통과, 런북 고침 없음, 원인 후보 1~2개(모두 근거 있음). Slack 전송 실패 0.
- **1번이 무효인 이유(시험 스크립트 버그)**: `amtool alert add` 에 `--end` 만 주면 Alertmanager 가 `startsAt` 을 `endsAt` 으로 채운다. 그래서 알람 시작이 2분 뒤(10:00:03)로 기록됐고, 응답기는 '시작 뒤 35초'를 그 시각에 맞춰 10:00:38 에 올렸다. 기록의 `first_report_seconds` 는 35.6 이지만 실제 보낸 때부터는 약 155초다. 이 PR 에서 `drill-alerts.sh` 가 `--start` 를 넣게 고치고(시험 2개) 1′ 로 다시 쟀다. Prometheus 가 내는 진짜 알람은 시작 시각을 넣으므로 해당 없다.
- 첫 보고 35초 중 약 25초는 일부러 기다린 시간이다(`min_post_delay_seconds: 35`, Alertmanager group_wait 30초 뒤에 원래 알람이 먼저 가게). 폴링 5~12초 + 조사 11~15초.
- 조사 1회 출력 토큰 약 1,200~1,470, 캐시 작성 약 2만.
- 시간당 상한 4건을 이 시간(09:58~10:17)에 모두 썼다.

## 남은 것
- 보고의 품질: 사용자 판정 **맞음**(2026-12-12, 기록 뒤 추가). 본문은 [../ai-log/2026-12-12-u4-responder-drills.md](../ai-log/2026-12-12-u4-responder-drills.md).
- 원 체크아웃의 래퍼는 이 PR 병합 뒤 새 것(이전 응답기 끝내기)이 된다. 지금 도는 응답기는 옛 래퍼로 떠 있지만 하나뿐이다.
