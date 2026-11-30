# ④ CollectorMissingVolume: 끊긴 동안 체결 누락

> **먼저**: 방금 PC 를 켰거나 절전에서 깨웠나? 그렇다면 장애가 아니다(의도된 중지). 시각만 운영 일지에 적고 끝낸다.

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- 끊겼다 다시 붙은 뒤 누적거래량이 건너뛰었다. 그만큼의 계약을 받지 못했다(확실한 누락). 심각도 warning.
- 절전에서 깨면 거의 항상 온다(2026-11-23~26 기록).

## 확인 명령

읽기만 한다.

```bash
q 'collector_missing_volume_total'
q 'increase(collector_missing_volume_total{kind="reconnect"}[10m])'
q 'collector_ws_reconnects_total'
$K -n margin-watch logs deploy/collector --since=1h | grep -v 'ingest stats' | grep -iE 'missing|gap|disconnect' | tail -20
powershell -NoProfile -Command "Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Power'} -MaxEvents 5 | Select-Object TimeCreated,Id"
```

## 조치

1. 전원 기록으로 절전·종료였는지 본다. 그렇다면 시각만 적는다.
2. 절전이 아니면 ③ 의 조치를 따른다.
3. **놓친 체결은 되살릴 방법이 확인되지 않았다**(`docs/history/open-items.md`). 빈 데이터를 손으로 채우지 않는다. 그 구간을 운영 일지에 적는다.

## 되돌리기

되돌릴 것이 없다(읽기만 한다).

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
