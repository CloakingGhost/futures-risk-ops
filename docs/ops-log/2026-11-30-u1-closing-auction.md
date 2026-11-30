# 2026-11-30 (월) U1 종가 단일가 신호·디스크 알람 배포

야간장 중에 배포했다(사용자 결정: 수집 공백을 감수하고 바로 배포. 계획한 창은 12/1 16:05). 키와 실제 시세 값은 없다.

| 시각(KST) | 사건 |
|---|---|
| 23:49 | `futures-risk-ops-collector:u1` 을 노드에 넣음. 마지막 레이어 해시 일치, 옛 `local` 은 되돌리기용으로 남음 |
| 23:49:24 | `helm upgrade collector`(캘린더 `--set-file`, `image.tag=u1`) → 리비전 3 |
| 23:49:31 | 로그에 `closing auction last 10 min` |
| 23:49:32 | `H0MFCNT0` 구독 성공, `SUBSCRIBED` |
| 23:49:53 | Prometheus 에 `collector_closing_auction` 0 |
| 23:49:59 | `helm upgrade margin-watch-rules` → 리비전 2(**collector 먼저, 규칙 나중**) |
| 23:52 | 규칙 8개 `health ok`, 울리는 알람은 Watchdog 뿐, collector 재시작 0 |

- 수집 공백 약 8초(23:49:24~23:49:32). 접근 토큰은 이때 새로 받지 않았다(다음 일봉 12/1 16:00 예약).
- 되돌리기(쓰지 않음): `helm rollback margin-watch-rules 1` 먼저, `helm rollback collector 2` 다음.

## 남은 것
- 첫 야간(05:50~06:00)·주간(15:35~15:45) 종가 단일가에 값 1·알람 0. 야간은 PC 가 켜진 날만.
- 장 시간 밖 수집 중단 알람 0건(Prometheus 기록).
