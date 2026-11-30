# ⑧ CollectorDailyCloseStale: 일봉 수집이 4일 넘게 멈춤

> **먼저**: 방금 PC 를 켰거나 절전에서 깨웠나? 그렇다면 장애가 아니다(의도된 중지). 시각만 운영 일지에 적고 끝낸다.

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- 일봉 작업이 마지막으로 성공한 지 100시간이 넘었다. 심각도 warning.
- **collector 가 다시 시작하면 값이 0 이 되어 그때까지의 정체는 보이지 않는다.** 그 뒤 첫 16:00 일봉이 성공하면 다시 채워진다. 하루만 건너뛴 것도 잡지 못한다.
- 절전이 길면 16:00 타이머가 늦어질 수 있다(2026-11-23·25 에 돌지 않음, 원인 추정. `docs/history/open-items.md`).

## 확인 명령

읽기만 한다.

```bash
q 'collector_daily_close_last_success_timestamp_seconds'
q '(time() - collector_daily_close_last_success_timestamp_seconds) / 3600'
$K -n margin-watch logs deploy/collector | grep -i 'daily close' | tail -10
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select count(*), min(trade_date), max(trade_date) from daily_bar"'
```

## 조치

1. 로그에서 실패 이유(HTTP 코드, 토큰)를 본다. KIS 점검 시간이면 다음 날 저절로 채워진다(최근 5영업일을 다시 받는다).
2. 5영업일 넘게 비었으면 장 닫힌 시간에 `lookbackDays` 를 늘려 한 번 채운다(`docs/deploy-k3d.md` 5단계). 재시작이 들어가므로 사용자가 정한다.
3. 키가 만료됐거나 막혔으면 KIS 홈페이지에서 확인한다. 키 값을 문서·로그·프롬프트에 붙이지 않는다.

## 되돌리기

`--set dailyClose.runOnStart=false --set dailyClose.lookbackDays=5` 로 돌려놓는다(장 닫힌 시간). 이미 받은 일봉은 같은 키로 덮어쓰므로 지울 것이 없다.

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
