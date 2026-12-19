# ② CollectorIngestLatencyP95High: 체결 적재 지연

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- 체결을 받아 DB 에 넣기까지 걸린 시간의 p95(100건 중 95번째로 느린 것)가 1초를 넘고 5분 이어졌다. 평소는 약 0.24초. 심각도 warning.
- 배치로 모아 쓰는 대기(최대 약 0.2초)가 들어 있다.
- 이 지연은 'collector 가 받은 때 → DB 에 들어간 때'다. KIS 가 체결한 때 → 받은 때(회선·KIS 쪽)는 따로 잰다(`collector_trade_to_receive_seconds`).
- 체결은 DB 에 들어가기 전 메모리 대기열(최대 100,000건, `collector.batch.queue-capacity`)에 쌓인다. DB 가 아예 멈춰도 주간장 평균 체결 속도(초당 약 3.85건)로 약 7시간은 잃지 않는다. 몰리는 시간(초당 최대 49~188건)이 겹치면 더 빨리 찬다. 넘치면 그 뒤 체결은 버려지고 `write queue full` 경고가 남는다.

## 확인 명령

읽기만 한다.

```bash
q 'histogram_quantile(0.95, sum by (le) (rate(collector_receive_to_commit_seconds_bucket[5m])))'
q 'sum(rate(collector_messages_received_total[5m]))'
q 'histogram_quantile(0.95, sum by (le) (rate(collector_trade_to_receive_seconds_bucket[5m])))'   # KIS·회선 쪽(받기까지)
q 'hikaricp_connections_active'
$K -n margin-watch top pod
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select count(*) from pg_stat_activity where state = '"'"'active'"'"'"'
$K -n margin-watch logs deploy/collector --since=30m | grep -E 'WARN|ERROR' | tail -20
```

DB 쪽(조치 2). 모두 읽기만 한다(미확인).

```bash
# 무엇을 기다리나(잠금·디스크 쓰기 등)
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select wait_event_type, wait_event, state, count(*) from pg_stat_activity group by 1,2,3 order by 4 desc"'
# 오래 걸리는 쿼리(10초 넘게)
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select pid, now() - query_start, left(query, 60) from pg_stat_activity where state <> '"'"'idle'"'"' and now() - query_start > interval '"'"'10 seconds'"'"'"'
# 잡지 못한 잠금 수
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select count(*) from pg_locks where not granted"'
```

## 조치

> **주의(모든 단계)**: 급히 재시작하지 않는다. 체결은 메모리 대기열(최대 100,000건)에 남아 있고, 재시작하면 대기 중인 것을 잃는다. 대기열이 넘치기 전(평균 속도로 약 7시간)에는 잃는 것이 없다.

1. 어느 구간이 느린지 본다. 받기까지(KIS·회선 쪽, 위 `trade_to_receive`)만 느리면 이 알람이 아니라 바깥 문제다(런북 ①·③ 을 본다). DB 에 넣는 구간(`receive_to_commit`)이 느린데 받는 양(`messages_received`)이 평소보다 크게 늘었으면 체결이 몰린 것이니 대기열이 따라잡기를 기다린다. 받는 양이 평소와 같으면 2 로.
2. DB 쪽을 본다(위 'DB 쪽' 명령). 잠금 대기·오래 걸리는 쿼리가 있으면 그 쿼리를 낸 쪽(이름·명령)을 기록하고 사람이 멈출지 정한다. 대기 이벤트가 디스크·CPU(`IO` 등)면 3·4 로. 아무것도 없으면 collector↔DB 사이(네트워크)가 느린 것이다: 운영 일지에 시각·지연 값을 남기고 회복을 지켜본다.
3. PC 가 바쁜지 본다(Windows 업데이트 설치, 백신 검사, 이미지 빌드, 테스트, 백업·복원 연습). 끝나기를 기다리면 저절로 풀린다.
4. postgres 파드의 메모리가 한도(limits 1Gi)에 가까우면 장 닫힌 시간에 한도를 올린다. `describe` 의 256Mi 는 요청(requests)이지 한도가 아니다.

## 되돌리기

멈춘 작업(빌드·백신)을 다시 하면 된다. 한도를 바꿨다면 `helm rollback postgres <리비전>`(장 닫힌 시간, 미확인).

## 고친 기록

- 2026-12-18(U7 1회차 뒤, 사용자 결정 Q3): 구간 가르기(조치 1), DB 쪽 확인을 두 번째로(조치 2·명령: 이것으로 잠금·디스크·그 사이 구간이 갈린다), '급히 재시작하지 않는다'를 번호 밖 주의로, 한도와 요청 구분. 근거: 1회차 F3(collector↔DB 지연 주입)에서 AI 가 커밋 구간까지 좁혔지만 런북에 다음 순서가 없었고, postgres 요청 256Mi 를 한도로 잘못 읽었다. 기준: 전자금융감독규정 제23조①1호(상황별 대응절차), 제25조(성능 사용 현황 분석), ISMS-P 2.9.2(장애 탐지·원인 분석 절차). 대기열 시간은 설정값 100,000 ÷ 실 DB 주간장 평균(12일 785,851건 ÷ 56.7시간). 이전 번호: 옛 1(PC 바쁨)·옛 2(백업) → 새 3, 옛 3(메모리) → 새 4, 옛 4(재시작 금지) → 주의 줄.

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
