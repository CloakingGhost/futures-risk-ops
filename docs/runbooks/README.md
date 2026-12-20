# 알람 런북

알람이 울리면 이 폴더에서 알람 이름과 같은 파일을 연다. 순서는 증상 → 확인 명령 → 조치 → 되돌리기 → 보고 대상이다. 알람 규칙은 `deploy/helm/margin-watch-rules/files/margin-watch.rules.yaml`.

어떤 경우들이 있는지 한 번에 보려면 [런북에는 어떤 경우가 있나](../runbook-cases.md).

| # | 알람 | 뜻 |
|---|---|---|
| ① | [CollectorNoTradeInSession](CollectorNoTradeInSession.md) | 장중 체결 수신 중단 |
| ② | [CollectorIngestLatencyP95High](CollectorIngestLatencyP95High.md) | 체결 적재 지연 |
| ③ | [CollectorReconnectsFrequent](CollectorReconnectsFrequent.md) | 재접속이 잦음 |
| ④ | [CollectorMissingVolume](CollectorMissingVolume.md) | 끊긴 동안 체결 누락 |
| ⑤ | [NodeDiskUsageHigh](NodeDiskUsageHigh.md) | 디스크 사용량 48GB 초과 |
| ⑥ | [DbConnectionsHigh](DbConnectionsHigh.md) | DB 연결 풀 80% 초과 |
| ⑦ | [PodRestartingRepeatedly](PodRestartingRepeatedly.md) | 파드 반복 재시작 |
| ⑧ | [CollectorDailyCloseStale](CollectorDailyCloseStale.md) | 일봉 수집이 4일 넘게 멈춤 |

**공통 원칙**: 장중(08:45~15:45, 18:00~06:00)에는 collector 를 건드리지 않는다(이미 수집이 멈춘 경우만 예외). PVC·DB 를 지우지 않는다. 확인 명령은 읽기만 한다.

## 준비 명령 (Git Bash)

```bash
export MSYS_NO_PATHCONV=1
K="kubectl --context k3d-margin-watch"
q() { $K get --raw "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy/api/v1/query?query=$(printf %s "$1" | od -An -v -tx1 | tr -d ' \n' | sed 's/../%&/g')"; echo; }
$K -n margin-watch get pods     # 여기서 막히면 Docker 가 꺼진 것이다
```

`q` 는 Prometheus 에 한 번 묻는다. 결과의 `value` 두 번째 값이 답이고 `"result":[]` 는 '해당 없음'이다.

## PC 켜기 점검표

Docker 자동 시작은 켜지 않는다(사용자 결정 2026-11-30). PC 를 켜거나 절전에서 깨운 뒤 순서대로 본다. PC 를 꺼 둔 시간의 공백은 장애로 보지 않는다.

1. Docker Desktop 을 켠다.
2. 파드가 모두 Running: `$K get pods -A`
3. 장 시간이면 구독 로그: `$K -n margin-watch logs deploy/collector --tail=20` 에 `state=SUBSCRIBED`. 장이 닫혔으면 `session gate closed`.
4. 백업 파일 날짜: PC 의 백업 폴더에 오늘(06:30 을 넘겼으면) 파일이 있는지, 없으면 예약 작업 결과와 `pull-backups.log`([deploy-k3d.md](../deploy-k3d.md) 의 '백업과 복원').
5. 울리는 알람: `q 'ALERTS{alertstate="firing"}'` 에 `Watchdog` 만 있다.

## 알람이 보지 못하는 것(사각지대)

고치지 않기로 하고 적어 둔 것이다(사용자 결정 2026-11-30). 상시 서버에서도 생기므로 v0.1 전에 다시 본다([open-items.md](../history/open-items.md)).

- (가) ~~collector 가 시작한 뒤 체결을 한 번도 받지 못하면~~, (나) ~~collector 가 죽어서 지표가 사라지면~~ → 2026-12-19 부터 ① 이 본다([런북](CollectorNoTradeInSession.md)). 지표가 사라지면 ②~④·⑧ 은 여전히 울리지 않는다.
- PC·Docker 가 꺼지면 Prometheus 도 꺼져 아무 알람도 오지 않는다.
- 백업 실패는 Slack 에 오지 않는다. 예약 작업 결과와 점검표로 본다.
- ⑥ risk 는 DB 를 한 번 쓰기 전에는 지표가 없다. ⑧ 은 재시작하면 0 부터 다시 센다.

## 알람 시험

`./deploy/monitoring/drill-alerts.sh`(확인만), `--send`(Slack 에 시험 알람 8개와 해소 8개), `--send --only <알람 이름>`(하나만, 발생 1과 해소 1). 보내기 전에 채널을 보는 사람에게 알린다. 요약에 `[시험]` 이 붙은 것은 시험이다.

## AI 보고 읽는 법

알람 뒤에 `[AI 분석] <알람 이름> …` 메시지가 같은 `#alerts` 에 붙을 수 있다(응답기가 켜져 있을 때, [ops-agent/README.md](../../ops-agent/README.md) '응답기').

- **참고다. 기준은 이 런북이다.** 순서는 그대로 증상 → 확인 명령 → 조치다. AI 보고의 원인 후보를 확인하지 않고 조치하지 않는다.
- AI 는 읽기만 했다(지표·로그·파드 상태). 재시작·삭제 같은 조치는 하지 않았고 할 수도 없다. 보고 끝의 '제안 조치'는 제안일 뿐이다(아래).
- 근거 인용은 응답기가 도구의 실제 결과와 대조해 남긴 것이다. 맞지 않는 근거는 버렸고 그 수를 적는다. 그래도 해석은 틀릴 수 있다.
- '확인하지 못한 것'에 있는 항목(PC 전원, DB 안의 데이터 등)은 사람이 본다.
- `[AI 분석][시험]` 은 시험 알람에 대한 보고다. `AI 조사 생략…`·`AI 분석 실패…` 한 줄이면 런북만 본다.
- 조사했던 알람이 모두 풀리면 `[종료 보고]` 초안이 온다(2026-12-19). 확정 원인·영향·재발 방지는 사람이 채운다.
- AI 보고가 오지 않아도 장애 처리는 같다(PC 절전·한도·응답기 꺼짐일 수 있다).

## AI 제안 조치 승인 (U5)

AI 보고에 `*제안 조치* <조치>` 줄이 있으면, 조치 실행기가 `#approvals` 에 같은 요청 ID 로 승인 메시지를 올린다([ops-agent/README.md](../../ops-agent/README.md) '조치 실행기').

1. **승인 전에 그 알람의 런북 '확인 명령'을 먼저 본다.** 승인 메시지의 '지금 값'은 실행기가 직접 읽은 값이지만, 판단 기준은 런북이다.
2. 런북의 조치와 같을 때만 승인한다. 다르거나 확신이 없으면 거부한다(10분 뒤 저절로 만료된다).
3. 승인해도 실행기가 실행 직전에 조건(장 시간, 횟수, 수집 상태)을 다시 보고, 걸리면 실행하지 않는다. 결과는 같은 메시지에 `감사 #순번 해시12` 와 함께 적힌다.
4. 이상하면 **긴급 중단** 버튼(또는 PC 의 `python -m ops_agent.actions stop`). 재개는 PC 에서 `resume --confirm` 만 된다.
5. Slack 이 안 되면 PC 에서 `list` 로 요청 ID 를 보고 `approve <ID>`·`reject <ID>`.

`[시험: dry-run]` 이 붙은 요청은 서버 dry-run 으로만 실행되어 클러스터가 바뀌지 않는다.

## 리플레이 연습 (U6)

런북은 실데이터 환경(`margin-watch`) 기준이다. 연습 환경 `margin-watch-replay` 에서 같은 장애를 일부러 넣어 보며 런북을 따라 해 볼 수 있다([../../chaos/README.md](../../chaos/README.md)).

- 연습 알람은 이름 앞에 `Replay` 가 붙고(`ReplayCollectorNoTradeInSession` 등) 요약이 `[리플레이]` 로 시작한다. **연습 응답기를 켰을 때만** 알람과 AI 보고가 `[연습용]` 을 붙여 `#alerts` 로 간다(2026-12-19). 런북은 접두어를 뗀 이름의 것을 본다.
- 연습 중 명령은 `-n margin-watch` 를 `-n margin-watch-replay` 로 바꿔 쓴다. 조치(재시작 등)를 연습할 때도 리플레이 네임스페이스에만 한다. 실행기(`mw-actions`)는 사람이 `propose … --replay` 로 올려 승인한 `[연습용]` 요청만 리플레이에서 실행한다.
- 장이 열린 동안에는 장애를 넣지 않는다(`chaos/` 스크립트가 거절한다). 연습이 끝나면 `./deploy/replay/down.sh`.

## 보고 대상

운영자 본인(이 PC 의 주인)과 Slack `#alerts`. 밖으로 보고할 곳은 없다.
