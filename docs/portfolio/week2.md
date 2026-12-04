# 2주차 숫자 모음 (U1~U3)

2026-12-04 작성(U3 PR-D). 숫자마다 출처를 붙였다. 확인하지 못한 숫자는 '미확인'으로 둔다. 시세 값(가격·거래량 절대값)은 적지 않고 비율과 시간만 적는다(절대 규칙 3).

## 운영

| 항목 | 숫자 | 출처 |
|---|---|---|
| 클러스터 운영 시작 | 2026-11-19 14:24 KST(compose → k3d 전환, 옛 collector 마지막 기록 14:24:18) | [ops-log 11-19 전환](../ops-log/2026-11-19-day8-cutover.md) |
| 적재 지연 p95(수신 → DB 커밋) | **0.24초**(p99 0.25초), 최근 7일 | Prometheus `histogram_quantile(0.95, sum by (le) (increase(collector_receive_to_commit_seconds_bucket[7d])))`, 2026-12-04 18:18 조회 |
| 체결 → 수신 p95 | 0.93초, 최근 7일(KIS 체결 시각 기준, 거래소·KIS 구간 포함) | 같은 방식, `collector_trade_to_receive_seconds_bucket` |
| 누락률(누적거래량 빈틈 / 전체 체결 수량) | **1.84%**, 최근 7일. 재접속 때문 1.83%, 스트림 안 빈틈 0.009% | `increase(collector_missing_volume_total[7d])` 를 종류별로, 분모는 같은 7일의 `tick_trade` 수량 합(읽기만, 값은 적지 않음) |
| 지표와 DB 의 체결 수 차이 | 0.004%(같은 7일, `collector_receive_to_commit_seconds_count` 증가량과 `tick_trade` 행 수) | 위와 같은 조회 |
| 재접속 | 최근 7일 9회 | `increase(collector_ws_reconnects_total[7d])` |
| 복구 시간 | 33초(postgres 준비 23초 + `pg_restore` 10초), 두 번째 29초 | [ops-log 11-30 백업](../ops-log/2026-11-30-u1-backup.md) |
| 알람·런북 | 알람 8개, 런북 8개, Slack 시험 16건(발생 8·해소 8) | [rules](../../deploy/helm/margin-watch-rules/files/margin-watch.rules.yaml), [runbooks](../runbooks/README.md), [ops-log 12-01](../ops-log/2026-12-01-u1-alert-drill.md) |
| AI 운영 조사(읽기 전용 MCP) | 서버 3종, 시험 275개 | [ops-agent](../../ops-agent/README.md), [ai-log 12-02](../ai-log/2026-12-02-u2-mcp-compare.md) |

- 누락률의 대부분(1.83%p)은 재접속 구간이다. 7일 안에 12/2 `wsl --shutdown` 뒤 Docker 가 다시 뜨지 않은 약 2시간 공백이 들어 있다([ops-log 12-02](../ops-log/2026-12-02-u1-followup.md)). 세션 시작부터 놓친 체결은 이 지표에 잡히지 않는다([open-items](../history/open-items.md) '알람 ④ 의 빈칸').
- Prometheus 보존은 7일(8GB)이라 그 앞 기간은 다시 잴 수 없다.

## CI·배포 (U3)

| 항목 | 숫자 | 출처 |
|---|---|---|
| CI 잡 | 7개 + 집계 `ci`(필수 검사) | [ci.md](../ci.md) |
| CI 첫 녹색 걸린 시간 | 약 2분 15초(가장 긴 잡 gradle 2분 6초), 2026-12-03 PR #28 | [ci.md](../ci.md), PR #28 |
| gitleaks | 이력 131커밋에서 0건 | [ci.md](../ci.md) 'gitleaks 가 찾았을 때' |
| Trivy | 처음 이미지마다 43건(HIGH 34, CRITICAL 9, 모두 Boot 3.3.5 라이브러리) → Boot 3.5.16 + 패치판 덮어쓰기로 0건, 고친 판이 Boot 4 에만 있는 2건은 만료일 둔 예외 | [ci.md](../ci.md) '첫 실행 결과와 조치' |
| 간헐 실패 시험 | 2개 모두 원인을 고침: `DailyCloseSchedulerTest`(1ms 이른 타이머, 시험 단언), `IngestThroughputTest`(시뮬레이터가 첫 구독자를 붙이기 전에 보낸 체결, PR #32). 러너에서 IngestThroughputTest 20회 중 실패 0(고치기 전), 경쟁 구간을 늘린 재현 시험 추가 | [ci.md](../ci.md), PR #28·#32 |
| 필수 검사 확인(S4) | 일부러 깨뜨린 PR #29: `ci` FAILURE → 병합 `BLOCKED` | PR #29 |
| release 첫 실행 | 두 앱 빌드·Trivy·GHCR 푸시·태그 PR 약 2분 30초 | [ci.md](../ci.md) '첫 release 결과' |
| GHCR | 공개 패키지 2개, 로그인 없이 `docker pull`(risk 138MB) | 같은 곳 |
| 반복 없음(S6) | 태그 PR 병합에서 release 0회, 시뮬레이터만 바꾼 병합에서 이미지 0개 | 같은 곳 |
| Argo CD 설치 | 51초, 메모리 합계 205Mi(컨트롤러 161·repo-server 39·redis 5, 기준 800MiB) | [ops-log 12-04 Argo CD](../ops-log/2026-12-04-u3-argocd.md) |
| 넘겨받기 | 앱 7개, 파드 재시작 0(차이 없는 4개는 그대로 Synced) | [ops-log 12-04 Argo CD](../ops-log/2026-12-04-u3-argocd.md) |
| collector 전환(GHCR 이미지) | 공백 약 25초, 재시작 1회 | [ops-log 12-04 Argo CD](../ops-log/2026-12-04-u3-argocd.md) |
| 자동 반영(S9-1) | Application 적용 1초 뒤 대시보드 변경이 사람 손 없이 반영. 태그 PR 병합 → 반영 시간은 미확인(다음 실제 배포 때) | [ops-log 12-04 Argo CD](../ops-log/2026-12-04-u3-argocd.md) |
| 장중 동기화 거절(S10) | 금 18:37 야간장 중 risk 동기화가 창에 막힘. 막힌 요청은 지움 | [ops-log 12-04 Argo CD](../ops-log/2026-12-04-u3-argocd.md) |
