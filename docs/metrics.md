# collector 지표 (고정 목록)

collector 가 내보내는 지표 11종의 이름과 뜻이다. Day 9 알람, Day 10 Prometheus MCP 허용 템플릿, 대시보드가 이 이름을 그대로 쓰므로 **2026-10-29 에 이름을 고정한다**.
바꿔야 하면 이 문서, `CollectorMetrics`, `CollectorMetricsTest.NAMES`, 알람·대시보드를 한 커밋에서 같이 고치고 아래 변경 기록에 남긴다.

## 어디서 보나

```
http://127.0.0.1:8081/actuator/prometheus   # 지표 (Prometheus 텍스트 형식)
http://127.0.0.1:8081/actuator/health       # 상태 (UP/DOWN, DB 연결 포함)
```

- 이 PC 안(127.0.0.1)에서만 열린다. 다른 기기에서는 접속되지 않는다. 다른 actuator 엔드포인트(env, beans, heapdump 등)는 열지 않는다.
- 포트 8081 은 risk(8080)와 겹치지 않게 골랐다. 바꾸려면 `--server.port=...`.
- Docker 안의 Prometheus 가 읽어야 할 때의 주소는 Day 9 에서 정한다. 그 전까지는 주소를 넓히지 않는다.
- 스프링이 자동으로 붙이는 `jvm_*`, `process_*`, `hikaricp_*`, `tomcat_*`, `http_server_requests_*` 도 함께 나온다. 이것들은 고정 대상이 아니다.

### risk 지표

```
http://127.0.0.1:8082/actuator/prometheus   # risk 지표 (Prometheus 텍스트 형식)
```

risk(8082)도 `/actuator/prometheus` 를 연다(2026-11-19 Day 9 PR 14). **스프링 자동 지표(`jvm_*`, `hikaricp_*`, `http_server_requests_*` 등)만 나오고 앱 고유 지표는 없다. 고정 대상이 아니다.** 알람·대시보드는 DB 연결 사용률(`hikaricp_connections_active` / `hikaricp_connections_max`)과 JVM 메모리, 요청 지연·오류 정도만 쓴다. collector 와 같이 127.0.0.1 로만 열린다(컨테이너는 `0.0.0.0`, 클러스터는 ClusterIP). env, beans, heapdump 등 다른 엔드포인트는 열지 않는다.

## 지표 11종

카운터는 새로 세지 않고 기존 카운터를 읽는다. 그래서 로그 `ingest stats` 줄의 숫자와 같다(아래 '로그 항목').

| # | Prometheus 이름 | 종류 | 라벨 | 뜻 | 로그 항목 |
|---|---|---|---|---|---|
| 1 | `collector_messages_received_total` | counter | `kind`=`trade`\|`quote`, `tr_id`=`H0IFCNT0`\|`H0MFCNT0`\|`H0IFASP0` | 받아서 파싱한 체결·호가 건수(프레임이 아니라 레코드 한 건씩). 형식이 틀려 버린 프레임은 세지 않는다 | `trade` 합 = `trades`, `quote` = `quotes` |
| 2 | `collector_trade_to_receive_seconds` | histogram | | 체결 시각(bsop_hour)에서 수신까지. 체결마다 한 번 | |
| 3 | `collector_receive_to_commit_seconds` | histogram | | 수신에서 tick_trade 배치 INSERT 가 끝날 때까지. 체결만 잰다(호가 제외). 중복으로 버려진 체결도 그 배치에 들었으면 센다 | `_count` = `written` + `duplicates` |
| 4 | `collector_ws_state` | gauge | `state`=`IDLE`\|`CONNECTING`\|`SUBSCRIBED`\|`BACKOFF` | 지금 상태만 1, 나머지 0 | `state` |
| 5 | `collector_ws_reconnects_total` | counter | | 끊긴 뒤 다시 구독(SUBSCRIBED)까지 된 횟수 | `recoveries` |
| 6 | `collector_missing_volume_total` | counter | `kind`=`reconnect`\|`stream` | 누적거래량 빈틈으로 계산한 누락 계약 수. `reconnect` 는 끊긴 동안(확실한 누락), `stream` 은 연결 중(KIS 묶음 전송일 수 있음) | `reconnect-missing`, `stream-missing` |
| 7 | `collector_market_session_open` | gauge | | 세션 캘린더(`config/session-calendar.yaml`)로 지금 주간장·야간장 안이면 1. 세션 게이트 설정(`collector.session.gating`)과 상관없다 | |
| 8 | `collector_token_expiry_timestamp_seconds` | gauge | | 웹소켓 접속키 만료 시각(유닉스 초). 받은 시각 + `collector.approval.key-ttl`(기본 24h, 가정). 아직 받지 않았거나 시뮬레이터면 0 | |
| 9 | `collector_last_trade_received_timestamp_seconds` | gauge | | 마지막 체결 수신 시각(유닉스 초). 아직 없으면 0 | |
| 10 | `collector_daily_close_last_success_timestamp_seconds` | gauge | | 일봉 작업(KIS 일봉을 daily_bar 에 upsert)이 마지막으로 성공한 시각(유닉스 초). 요청이 모두 성공한 실행만 센다. 아직 없거나 일봉 수집이 꺼져 있으면(시뮬레이터) 0 | |
| 11 | `collector_closing_auction` | gauge | | 지금 종가 단일가 구간(세션 안이면서 마감까지 `closing_auction_minutes` 이하)이면 1. 체결이 없어도 정상인 구간이다. 특수 개장으로 마감이 옮겨지면 같이 옮겨진다. 세션 게이트 설정과 상관없다 | |

- 1·4·6 은 라벨 조합을 처음부터 0 으로 내보낸다. 알람식이 '값 없음' 을 따로 다루지 않아도 된다.
- 2·3 의 `_count`, `_sum`, `_max`, `_bucket{le=...}` 가 함께 나온다.

### 히스토그램 칸

| 지표 | 칸 경계(초) |
|---|---|
| `collector_trade_to_receive_seconds` | 0.5, 1, 1.5, 2, 3, 5, 10, 30, 60 |
| `collector_receive_to_commit_seconds` | 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10 |

## 가정과 한계

- **체결→수신은 0~1초 부풀려진다.** bsop_hour 가 초 단위(HHMMSS)라 체결 시각을 그 초의 시작으로 본다. 그래서 1초 아래 칸을 잘게 나누지 않았다.
- **PC 시계에 따라 달라진다.** 수신 시각은 PC 시계, 체결 시각은 KIS 시계다. 계산이 음수면(PC 시계가 늦으면) 0 으로 센다. `_sum` 이 계속 0 에 가까우면 지연이 없는 것이 아니라 PC 시계가 늦을 수 있다. Windows 시간 동기화를 먼저 확인한다.
- **수신→커밋에는 배치 대기가 들어 있다.** 기본 설정(`collector.batch.flush-interval-ms=200`, `max-size=500`)이면 체결이 뜸할 때 최대 약 0.2초를 모았다가 쓴다.
- **접속키 만료 24시간은 KIS 공식 문서에 있다**(2026-11-17 확인). 같은 문서가 '접속키는 세션 연결 시 처음 한 번만 쓰므로 인증 뒤에는 새로 받지 않아도 365일 수신할 수 있다'고 한다. 그래서 **연결이 이어지는 동안 이 지표가 만료 시각을 지나도 문제가 아니다**(Day 9 알람을 '만료 1시간 전'으로 걸면 연결이 멀쩡한데 울린다. 알람은 접속 실패나 `collector_ws_state` 로 건다). 접속키는 접속할 때만 쓰므로, collector 는 접속할 때 만료 1시간 전부터 새 키를 받는다. KIS 가 구독을 접속키 문제로 거절하면 키를 버리고 다시 붙는다(2026-10-30 Day 4 추가). 만료 시각 지표는 새 키를 받을 때마다 바뀐다.
- **재접속 횟수는 성공한 재접속만 센다.** 계속 실패하는 동안에는 늘지 않으니 `collector_ws_state{state="BACKOFF"}` 를 같이 본다.
- **일봉 지표는 거래일마다 한 번 갱신된다**(2026-11-16 Day 7 추가). 평소 16:00, 주간장 마감이 늦은 날은 마감 15분 뒤에 돈다. 설정한 시장 코드(`collector.daily-close.markets`, 기본 F) 요청 중 하나라도 실패하면 그 실행은 성공으로 세지 않아 값이 멈춘다. 시뮬레이터는 일봉 수집을 끄므로 늘 0 이다. 알람은 '값이 0 이 아닌데 오래됨' 으로 써서 시뮬레이터에서 울리지 않게 하고, 휴장일이 낀 주말(최대 4일)을 견디도록 기준을 넉넉히 둔다(Day 9 에서 확정).
- **종가 단일가(15:35~15:45)에는 체결이 없어도 정상이다.** 2026-11-17 에 마지막 체결이 15:34:59 였고 다음 체결이 15:45:00 이었으며, collector 로그에 수신 공백 경고(`StallWatch`, 15:35:58)가 났다. 그래서 '장중 2분 넘게 체결 없음' 알람을 `collector_market_session_open` 만으로 걸면 **거래일마다 15:37 쯤 울린다.** Day 9 에서 이 구간을 알람 조건에서 빼거나(세션 캘린더에 종가 단일가 시각을 더하거나) 따로 정한다. **야간장에도 같은 구간이 있다**(2026-11-18 확인: 마지막 일반 체결 05:49:55 다음 체결이 06:00:00). 수능일은 확인하지 못했다.
  - **[2026-11-30 갱신]** 2026-11-19 수능일은 마감이 16:45 라서 이 구간이 16:35~16:45 로 옮겨졌고, 고정 시각으로 뺀 Day 9 규칙이 그날 오탐을 냈다. 그래서 알람은 시각 대신 `collector_closing_auction`(세션 캘린더에서 계산)으로 뺀다.
- **마감 뒤 10초는 접속이 남아 있다**: collector 는 세션이 끝난 뒤 `collector.session.disconnect-linger`(기본 10초) 동안 접속을 유지한다(마감 정각에 찍히는 종가 체결을 받으려고). 이 10초 동안 `collector_market_session_open` 은 0 인데 `collector_ws_state{state="SUBSCRIBED"}` 는 1 이다. 알람은 '세션이 닫혔는데 구독 중'을 이상으로 보지 않는다.
- **한산한 야간에도 수신 공백 경고가 난다**: 임계값 60초라서 2026-11-18 밤~11-19 아침 하룻밤에 `StallWatch` 경고가 5번 났다. 4번은 한산한 시간대(21:11, 03:57, 04:14, 04:47)로 76~85초 뒤 체결이 저절로 이어졌고, 1번은 야간 종가 단일가(05:50, 약 10분 무체결)다. 접속 끊김과 누락 거래량 증가는 없었다. '구독 중 체결 없음'만으로 알람을 걸면 야간에 매일 울리므로, Day 9 에서는 세션별 임계값을 두고 종가 단일가 구간을 뺀다.
- **세션 지표 이름**: 30일 계획 Day 9 본문은 `collector_session_active` 라고 적었지만, Day 3(계획 V2)에서 정한 `collector_market_session_open` 을 쓴다. 계획 문서는 Day 4 PR 뒤 점검 때 원문을 남긴 채 고친다.

## 알람식 예시 (Day 9 에서 확정)

아직 알람을 만들지 않았다. 이 지표로 Day 9 수집 쪽 알람을 계산할 수 있는지만 확인한 예시다.

```promql
# 장중 2분 넘게 체결 없음
collector_market_session_open == 1
  and time() - collector_last_trade_received_timestamp_seconds > 120

# 적재 p95 (5분)
histogram_quantile(0.95, sum by (le) (rate(collector_receive_to_commit_seconds_bucket[5m])))

# 10분 동안 재접속 3회 이상
increase(collector_ws_reconnects_total[10m]) >= 3

# 끊긴 동안 누락 발생
increase(collector_missing_volume_total{kind="reconnect"}[10m]) > 0

# 접속키 만료 1시간 전 (0 은 '없음' 이라 뺀다)
collector_token_expiry_timestamp_seconds > 0
  and collector_token_expiry_timestamp_seconds - time() < 3600

# 일봉이 5일 넘게 안 들어옴 (0 은 '꺼짐 또는 아직 없음' 이라 뺀다. 5일은 휴장일이 낀 주말을 견디는 값)
collector_daily_close_last_success_timestamp_seconds > 0
  and time() - collector_daily_close_last_success_timestamp_seconds > 5 * 86400
```

## 출력 예시 (합성: 시뮬레이터 값)

시뮬레이터(`--rate.ticks-per-second=20 --clock.start=2026-11-02T10:00:00`)에 붙인 collector 에서 받은 출력 일부다. 실제 시세가 아니다.

```
collector_messages_received_total{kind="quote",tr_id="H0IFASP0"} 199.0
collector_messages_received_total{kind="trade",tr_id="H0IFCNT0"} 199.0
collector_messages_received_total{kind="trade",tr_id="H0MFCNT0"} 0.0
collector_receive_to_commit_seconds_bucket{le="0.1"} 79
collector_receive_to_commit_seconds_bucket{le="0.25"} 198
collector_receive_to_commit_seconds_count 198
collector_ws_state{state="SUBSCRIBED"} 1.0
collector_market_session_open 1.0
collector_token_expiry_timestamp_seconds 0.0
collector_daily_close_last_success_timestamp_seconds 0.0
```

## 변경 기록

- 2026-10-29: 처음 고정(Day 3 PR 6). 9종, 라벨, 히스토그램 칸.
- 2026-11-16: 10번째 지표 `collector_daily_close_last_success_timestamp_seconds` 를 더함(Day 7 PR 10). 기존 9종의 이름·라벨·칸은 그대로다.
- 2026-11-30: 11번째 지표 `collector_closing_auction` 을 더함(U1 PR-A). 알람 ①(`CollectorNoTradeInSession`)이 고정 시각 대신 이 지표로 종가 단일가를 뺀다. 기존 10종의 이름·라벨·칸은 그대로다.
- 2026-11-19: risk(8082)에도 `/actuator/prometheus` 를 열었다(Day 9 PR 14). 스프링 자동 지표만 나오며 collector 10종의 이름·라벨·칸은 그대로다.
