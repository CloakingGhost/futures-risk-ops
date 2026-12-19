# ① CollectorNoTradeInSession: 장중 체결 수신 중단

> **먼저**: 방금 PC 를 켰거나 절전에서 깨웠나? 그렇다면 장애가 아니다(의도된 중지). 시각만 운영 일지에 적고 끝낸다.

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

심각도 critical. 아래 가운데 하나다. 알람 설명 글로 가른다.

- 세션이 열려 있는데 마지막 체결을 받은 지 120초가 넘었고 2분 이어졌다(멈춘 지 약 4분 뒤에 온다).
- 세션이 열려 있는데 collector 가 **시작한 뒤 체결을 한 번도 받지 못했다**(KIS 접속·구독 실패 포함, 2026-12-19 부터).
- **collector 가 꺼져 있다(0대)**: 누군가 0대로 내렸다. 기다리지 않고 바로 온다(지표를 읽는 간격 때문에 최대 20초쯤). 장 시간과 상관없고, 일부러 끈 경우에도 온다. 4시간마다 다시 온다(2026-12-19 부터).
- **collector 가 시작하지 못하고 되풀이해 죽는다**: 시작하다 죽기를 되풀이한다(CrashLoopBackOff). 기다리지 않고 온다. 대부분 방금 배포한 설정이 원인이고 저절로 낫지 않는다(2026-12-19 부터).
- **collector 가 떠 있지 않다**: 켜져 있어야 하는데 준비된 파드가 2분 넘게 없다. 장 시간과 상관없다. 뜨는 데 2분 넘게 걸리는 배포나 PC 부팅 직후에도 올 수 있다.
- 종가 단일가(마감 전 10분)는 `collector_closing_auction` 으로 빼므로 이 시간의 공백으로는 울리지 않는다.
- **울리지 않는 경우**: collector 파드는 준비됐는데 지표만 읽히지 않을 때. PC·Docker 가 꺼졌을 때. [README](README.md) 의 사각지대.

## 확인 명령

읽기만 한다.

```bash
q 'collector_ws_state == 1'
q 'time() - collector_last_trade_received_timestamp_seconds'
q 'collector_market_session_open'
q 'collector_closing_auction'
$K -n margin-watch get pods
$K -n margin-watch logs deploy/collector --tail=50
$K -n margin-watch logs deploy/collector --since=30m | grep -v 'ingest stats' | grep -E 'WARN|ERROR|SUBSCRIBE' | tail -20
```

## 조치

1. `collector_ws_state` 가 `BACKOFF` 면 재접속을 되풀이하는 중이다. 인터넷·VPN 을 확인하고 기다린다(지수 백오프라 저절로 붙는다).
2. `SUBSCRIBED` 인데 체결이 없으면 시장이 실제로 멈췄는지 본다(서킷브레이커, 임시 휴장, 특수 개장). 멈춘 것이면 기록만 한다. 특수 개장·휴장이 `config/session-calendar.yaml` 에 없으면 더한다.
3. 시장은 움직이는데 10분 넘게 체결이 없으면 collector 를 다시 띄운다: `$K -n margin-watch rollout restart deploy/collector`(미확인). **접근 토큰 발급이 늘 수 있으므로 한 번만 한다.** 수집이 이미 멈춘 상태라 장중에도 잃을 것이 없다. 조치 실행기가 켜져 있으면 `#approvals` 의 승인 버튼으로도 할 수 있다(collector 조치가 켜진 뒤, [README](README.md) 'AI 제안 조치 승인').
4. `collector 가 꺼져 있다(0대)` 나 `collector 가 떠 있지 않다` 알람이면: `$K -n margin-watch get deploy collector` 가 0/0 인지 본다. 일부러 끈 것(점검, 평가 시험)이면 기록만 한다. 아니면 `#approvals` 의 '되살림' 승인 버튼이나 `./deploy/argocd/sync.sh collector`(창 안)로 켠다. 켜면 KIS 접근 토큰이 새로 발급될 수 있으니 하루 한 번만 한다. 0/1(파드는 있는데 준비 안 됨)이면 ⑦ 런북처럼 로그를 본다.
5. `collector 가 시작하지 못하고 되풀이해 죽는다` 알람이면 사람이 설정을 고친다. 재시작·멈춤으로는 낫지 않는다. `$K -n margin-watch logs deploy/collector --previous --tail=50` 의 마지막 예외와 `$K -n margin-watch describe deploy collector` 의 환경변수를 맞춰 보고(아래 '환경변수 실수 네 가지'), 잘못된 값을 `deploy/helm/collector/values.yaml` 에서 고쳐 PR·병합한 뒤 `./deploy/argocd/sync.sh collector`(창 안)로 반영한다.

## 환경변수 실수 네 가지

| 실수 | 나타나는 모습 | 볼 곳 |
|---|---|---|
| 없음 | 시작 실패. 로그에 이름이 나온다(`environment variable POSTGRES_USER is required`. 2026-12-19 전의 이미지는 DB 계정이 없어도 '비밀번호가 틀렸다'로 보인다). Secret 에 키가 없으면 로그도 없이 `CreateContainerConfigError` | 로그, `describe pod` 의 Events |
| 형식이 틀림 | 시작 실패. `Failed to bind properties under 'collector...'` 에 이름과 값 | 로그 |
| 값이 틀림(DB) | 시작 실패. 로그에 `Check environment variable(s): ...` 로 볼 변수를 적는다(2026-12-19 부터) | 로그, 배포의 환경변수 |
| 값이 틀림(KIS 앱키) | **죽지 않는다.** `BACKOFF` 를 되풀이하고 `approval request failed with HTTP 4xx (check environment variables ...)` 를 남긴다. 장중에만 ① 의 '체결을 한 번도 받지 못했다'로 울린다 | 로그 |
| 이름 오타 | 시작 실패. `bad environment: ...` 에 틀린 이름과 맞는 이름(2026-12-19 부터. 그 전에는 조용히 무시되고 기본값으로 떴다) | 로그 |

## 되돌리기

재시작은 되돌릴 것이 없다. 캘린더를 고쳐 올렸다면 `helm --kube-context k3d-margin-watch -n margin-watch history collector` 로 앞 리비전을 보고 `helm rollback collector <리비전>`(미확인). 규칙과 collector 를 함께 되돌릴 때는 **규칙 먼저**.

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
