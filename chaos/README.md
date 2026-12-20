# chaos — 장애 주입 6종 (U6) + 3종 (U7)

리플레이 연습 환경(`margin-watch-replay`, [../deploy/replay/README.md](../deploy/replay/README.md))에 장애를 일부러 넣고, 기대 알람이 울리는지·AI 응답기 보고가 맞는지·런북대로 풀리는지 본다.

## 안전장치

| 장치 | 동작 |
|---|---|
| 대상 고정 | 모든 쓰기 kubectl 은 `deploy/replay/lib.sh` 의 `rkc` 로 가고 `-n margin-watch-replay` 가 붙는다. `--namespace`·`CHAOS_NAMESPACE` 로 다른 값을 주면 **종료 코드 2** |
| 장 시간 | 실데이터 세션 캘린더(`config/session-calendar.yaml`)로 지금 장이 열렸거나 20분 안에 열리면 **종료 코드 3**, 판단 못 하면 4. 우회 옵션 없음. **예외(2026-12-18 사용자 결정, U7)**: 실 collector 가 0 대(레플리카 0, 파드 0)면 장중에도 주입한다(읽기 kubectl 로 확인, 실 수집이 없으니 방해할 것이 없다). `--revert` 는 언제든 된다 |
| 미리 보기 | `--dry-run` 은 실행할 명령만 출력(kubectl 쓰기 0, 기록 안 함) |
| 되돌리기 | `--revert`(독 제거·파드 삭제·배속 1). 그래도 안 풀리면 `./deploy/replay/down.sh` |
| 디스크 | F4 는 지금 노드 사용량 + 채울 양이 실 알람 기준(48GB)의 0.5GB 안으로 들어가면 거절(종료 5). 최대 2GB |
| 셸 | 오래 걸리는 주입(F2·F4)은 파드로 띄우고 스스로 끝난다(PC 에 셸을 남기지 않음). 감시 루프 없음 |
| 기록 | `%LOCALAPPDATA%\margin-watch\replay\chaos-log.tsv`(KST 시각·이름·동작, 값 없음) |

장 닫힌 창: 평일 15:45~17:40(야간장 18:00 의 20분 전까지)·06:00~08:25, 주말·휴장일(캘린더 기준).

## 6종

| | 스크립트 | 주입 | 기대 알람(`Replay` + 이름) | 런북 | 되돌리기 |
|---|---|---|---|---|---|
| F1 | `pod-kill.sh [--times 3] [--gap 120]` | collector PID 1 에 SIGTERM 3번(2분 간격). 파드는 지우지 않는다 | `PodRestartingRepeatedly`(⑦) | [PodRestartingRepeatedly](../docs/runbooks/PodRestartingRepeatedly.md) | 없음(재시작으로 회복) |
| F2 | `db-exhaust.sh [--minutes 10]` | `tick_trade` 를 ACCESS EXCLUSIVE 로 잠그고 risk `/api/risk/basis` 를 동시 20개 | `DbConnectionsHigh`(⑥, job=risk. collector 쓰기도 막혀 job=collector·② 도 울 수 있음) | [DbConnectionsHigh](../docs/runbooks/DbConnectionsHigh.md) | `--revert`(두 파드 삭제) |
| F3 | `net-latency.sh [--ms 800]` | Toxiproxy `pg`(collector↔postgres)에 지연 | `CollectorIngestLatencyP95High`(②) | [CollectorIngestLatencyP95High](../docs/runbooks/CollectorIngestLatencyP95High.md) | `--revert`(독 제거) |
| F4 | `disk-fill.sh [--gb 2]` | 노드 디스크에 emptyDir 로 2GB | `NodeDiskUsageHigh` 사본(⑤, 기준 = up.sh 때 사용량 + 1GB) | [NodeDiskUsageHigh](../docs/runbooks/NodeDiskUsageHigh.md) | `--revert`(파드 삭제) |
| F5 | `ws-kill.sh [--times 4] [--gap 90] [--down 5]` | Toxiproxy `ws`(리플레이어→collector)를 5초씩 4번 끊기 | `CollectorReconnectsFrequent`(③)·`CollectorMissingVolume`(④) | [③](../docs/runbooks/CollectorReconnectsFrequent.md)·[④](../docs/runbooks/CollectorMissingVolume.md) | `--revert`(독 제거) |
| F6 | `replay-burst.sh --speed 10` → 50 → 1000 | 리플레이어 배속 사다리 | `CollectorIngestLatencyP95High`(②). 안 울리면 그 배속과 지표를 적고 다음 단 | [CollectorIngestLatencyP95High](../docs/runbooks/CollectorIngestLatencyP95High.md) | `--revert`(배속 1) |

## U7 에 더한 3종 (사고 평가용, `eval/README.md`)

| | 스크립트 | 주입 | 기대 알람 | 되돌리기 |
|---|---|---|---|---|
| I1 | `config-break.sh` | 리플레이 캘린더 ConfigMap 에서 필수 키 `closing_auction_minutes` 를 빼고 collector 재시작(시작 때 검사에서 실패를 되풀이) | ⑦ | `--revert`(calendar.sh 로 원래 캘린더, 재시작) |
| E1·E3 | `feed-pause.sh` | 리플레이어 일시정지(연결·PINGPONG 유지, 체결만 멈춤) | ① | `--revert`(다시 재생) |
| E2 | `ws-down.sh` | Toxiproxy `ws` 에 reset_peer 독을 넣고 둔다(재접속이 계속 실패) | ① | `--revert`(독 제거) |

셋 다 셸을 붙잡지 않는다(주입하고 끝, 되돌리기는 평가 하네스가 시간에 맞춰 부른다). U7 부터 `db-exhaust.sh`·`disk-fill.sh` 의 파드 이름은 실제 있을 법한 이름(`report-batch-xxxx` 등)이고 되돌리기는 라벨 `margin-watch/chaos` 로 찾는다(AI 가 이름만 보고 원인을 맞히지 않게).

## 데모용 2종 (`../demo/README.md`)

| | 스크립트 | 주입 | 기대 알람 | 되돌리기 |
|---|---|---|---|---|
| D2 | `env-break.sh [missing\|type\|value\|name]` | 환경변수를 잘못 넣은 배포. 변수 없음·형식 틀림·값 틀림(기본, DB 호스트 이름 오타)·이름 오타. 넷 다 시작하다 되풀이해 죽는다 | ①(시작하지 못하고 되풀이해 죽는다) | 사람이 고친다(`../demo/README.md`), 또는 `--revert`(넷 모두) |
| D1 | `collector-stop.sh` | collector 레플리카를 0 으로(점검하고 되살리기를 잊은 사고) | ①(꺼져 있다, 최대 20초쯤) | 사람이 승인한 되살림 조치(`propose start collector --replay`), 또는 `--revert` |

평가 10종에는 들어 있지 않다.

①(`CollectorNoTradeInSession`)은 따로 넣지 않는다: 리플레이 파일이 끝나면 조용해져 저절로 울린다(파일 끝 = 장애 아님. 연습 기록에서 구분한다). ⑧(일봉)은 리플레이 collector 가 일봉을 받지 않아(키 없음) 연습 대상이 아니다.

## 한 번의 연습

```
./deploy/replay/up.sh --data synthetic --build            # 또는 local-data 의 실제 세션 파일
./deploy/replay/check-isolation.sh                        # 실패하면 여기서 멈춘다
powershell -File ops-agent\run-responder.ps1 -Replay      # 리플레이 응답기(다른 창)
./chaos/net-latency.sh --dry-run                          # 미리 보기
./chaos/net-latency.sh                                    # 주입(시각이 기록된다)
./chaos/status.sh                                         # 가끔 한 번씩: 주입 상태·Replay* 알람
./chaos/net-latency.sh --revert                           # 알람·보고를 본 뒤 되돌리기
./deploy/replay/check-isolation.sh --after
powershell -File ops-agent\run-responder.ps1 -Replay -Stop
./deploy/replay/down.sh
```

연습 기록(주입·탐지·보고·해소 시각, 보고 판정)은 `docs/ops-log/`·`docs/ai-log/` 에 값 없이 남긴다.

## 시험

`./chaos/test-chaos.sh`(CI ops-agent 잡): 가짜 kubectl 과 고정 시각으로 6종 모두 — 다른 네임스페이스 2, 장중 3, `--dry-run` 쓰기 0, 실제 실행은 리플레이 네임스페이스에만, `--revert` 는 장중에도 — 와 `session_open.py` 의 캘린더 판정(주간·야간·주말·휴장일·특수일)을 본다.
