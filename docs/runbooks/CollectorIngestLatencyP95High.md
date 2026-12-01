# ② CollectorIngestLatencyP95High: 체결 적재 지연

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- 체결을 받아 DB 에 넣기까지 걸린 시간의 p95(100건 중 95번째로 느린 것)가 1초를 넘고 5분 이어졌다. 평소는 약 0.24초. 심각도 warning.
- 배치로 모아 쓰는 대기(최대 약 0.2초)가 들어 있다.

## 확인 명령

읽기만 한다.

```bash
q 'histogram_quantile(0.95, sum by (le) (rate(collector_receive_to_commit_seconds_bucket[5m])))'
q 'sum(rate(collector_messages_received_total[5m]))'
q 'hikaricp_connections_active'
$K -n margin-watch top pod
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select count(*) from pg_stat_activity where state = '"'"'active'"'"'"'
$K -n margin-watch logs deploy/collector --since=30m | grep -E 'WARN|ERROR' | tail -20
```

## 조치

1. PC 가 바쁜지 본다(Windows 업데이트 설치, 백신 검사, 이미지 빌드, 테스트). 끝나면 저절로 풀린다.
2. 백업·복원 연습이 돌고 있으면 끝나기를 기다린다.
3. postgres 파드의 메모리가 한도(1Gi)에 가까우면 장 닫힌 시간에 한도를 올린다.
4. 체결은 메모리 대기열에 남아 있으므로 급히 재시작하지 않는다(재시작하면 대기 중인 것을 잃는다).

## 되돌리기

멈춘 작업(빌드·백신)을 다시 하면 된다. 한도를 바꿨다면 `helm rollback postgres <리비전>`(장 닫힌 시간, 미확인).

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
