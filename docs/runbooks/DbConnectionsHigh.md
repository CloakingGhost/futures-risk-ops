# ⑥ DbConnectionsHigh: DB 연결 풀 80% 초과

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- 한 앱의 DB 연결 풀(기본 10개)이 80% 넘게 쓰이고 5분 이어졌다. 심각도 warning.
- risk 는 DB 를 한 번 쓰기 전에는 이 지표가 없다(2026-11-30 확인). 그동안 risk 쪽은 감시되지 않는다.

## 확인 명령

읽기만 한다.

```bash
q 'sum by (job) (hikaricp_connections_active) / sum by (job) (hikaricp_connections_max)'
q 'hikaricp_connections_pending'
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select coalesce(application_name, '"''"'), state, count(*) from pg_stat_activity group by 1,2 order by 3 desc"'
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select count(*) from pg_locks where not granted"'
$K -n margin-watch logs deploy/risk --since=30m | grep -E 'WARN|ERROR' | tail -20
```

## 조치

1. 어느 앱인지(job) 본다. risk 면 무거운 조회를 되풀이하는 화면·스크립트를 끈다.
2. 오래 열려 있는 psql(수동 접속)이 잠금을 잡고 있으면 그 창을 닫는다.
3. risk 를 다시 띄우는 것은 수집에 영향이 없다: `$K -n margin-watch rollout restart deploy/risk`(미확인). collector 는 장 닫힌 시간에만 다시 띄운다. risk 재시작은 `#approvals` 의 승인 버튼으로도 할 수 있다([README](README.md) 'AI 제안 조치 승인').

## 되돌리기

재시작은 되돌릴 것이 없다.

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
