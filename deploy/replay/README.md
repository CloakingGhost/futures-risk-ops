# deploy/replay — 리플레이·장애 연습 환경

저장된 체결을 원래 간격의 N분의 1로 같은 파이프라인(collector → postgres → risk → 지표·알람)에 다시 흘려, 장애 주입(`chaos/`)과 AI 응답기를 실데이터와 섞지 않고 연습한다(U6, 계획 Day 16).
**시험할 때만 띄우고 끝나면 지운다.** 상시로 두지 않는다(PC 메모리).

## 구성

```
margin-watch-replay 네임스페이스 (NetworkPolicy: 밖·margin-watch 로 못 나감)
  replayer ─ws─► toxiproxy:18080 ─► collector(profile replay, source=REPLAY, KIS 키 없음, 리플레이 캘린더)
                                        │ jdbc
                 toxiproxy:5432 ◄───────┘
                     │
                 postgres(1Gi PVC, 무작위 비밀번호) ◄── risk(source=REPLAY)
  PrometheusRule margin-watch-replay-rules: Replay* 8개(env=replay). Alertmanager 는 이 이름을 Slack 으로 보내지 않는다(null)
```

| 파일 | 뜻 |
|---|---|
| `up.sh --data <파일\|synthetic> [--speed N] [--build]` | 띄우기. 노드 메모리 여유 1.5GiB 미만이면 멈춘다 |
| `down.sh` | 네임스페이스째 지우기(릴리스·PVC·Secret·규칙·Role 함께) |
| `check-isolation.sh [--after]` | 섞임 확인(읽기만). 실패하면 장애 주입을 시작하지 않는다 |
| `export-session.sh --list \| --date D \| --synthetic` | 재생 파일 만들기 |
| `reset-db.sh` | 리플레이 DB 체결·호가 비우기 |
| `calendar.sh` | 리플레이 캘린더(오늘부터 3일, 00:05~23:55 주간장, 야간 닫음, 주말 포함) |
| `rules.sh` | 실 규칙 → `Replay*` 사본 |
| `check.sh` | 정적 검사(CI). `test-replay.sh`(가짜 kubectl), `test-rules.sh` |
| `manifests/`, `values/` | 네임스페이스·NetworkPolicy·읽기 Role·Toxiproxy·리플레이어, 차트 값 |

## 순서

```
./deploy/replay/export-session.sh --list                    # 실 DB 최근 5거래일 주간장 건수(가격 없음)
./deploy/replay/export-session.sh --date 2026-12-14         # → ../local-data/replay/2026-12-14-day.csv.gz (저장소 밖)
./deploy/replay/up.sh --data ../local-data/replay/2026-12-14-day.csv.gz --build
./deploy/replay/check-isolation.sh
...                                                          # 배속 바꾸기, chaos/
./deploy/replay/check-isolation.sh --after
./deploy/replay/down.sh
```

데모·공개 자료는 `--data synthetic` 만 쓴다. 실제 체결 파일·그 화면은 저장소·이슈·블로그에 올리지 않는다(절대 규칙 3).

## 배속 바꾸기

제어 HTTP 는 리플레이어 파드 안 127.0.0.1:18090 에만 열린다(NetworkPolicy 를 열지 않으려고).

```
kubectl --context k3d-margin-watch -n margin-watch-replay exec deploy/replayer -- \
  bash -c 'exec 3<>/dev/tcp/127.0.0.1/18090; printf "POST /replay/speed?x=10 HTTP/1.0\r\n\r\n" >&3; cat <&3'
```

`/replay`(상태), `/replay/pause`, `/replay/resume` 도 같은 방식이다. `chaos/replay-burst.sh` 가 이 호출을 감싼다.

## 격리(무엇이 실데이터와 나뉘나)

| 무엇 | 어떻게 |
|---|---|
| DB | 리플레이 네임스페이스 안 postgres, 비밀번호는 `up.sh` 가 무작위로(화면·파일에 남기지 않음). NetworkPolicy 가 실 postgres 로 나가는 것을 막는다 |
| KIS | `profile: replay` 는 KIS Secret 을 참조하지 않는다. 리플레이 네임스페이스에 KIS Secret 이 없다 |
| 알람 | 실 규칙은 `namespace="margin-watch"` 만 본다. 리플레이 규칙은 `Replay*` 이름·`env: replay` 라벨이고 Alertmanager 는 이 이름을 Slack 으로 보내지 않는다 |
| MCP·응답기 | MCP 는 시작 때 `MW_TARGET_NAMESPACE` 로 읽을 네임스페이스 하나를 고른다(기본 margin-watch). 실행기는 사람이 `--replay` 로 올리고 승인한 요청만 여기에 쓴다(2026-12-19). 쓰기 계정이 구역마다 다르고 서로의 네임스페이스에 권한이 없다(`manifests/operator-rbac.yaml`) |
| 대시보드 | `namespace` 변수(기본 margin-watch) |
| 이미지 | collector·risk 는 실데이터와 같은 GHCR 태그. 리플레이어는 로컬 빌드(`--build`, k3d 에 import) |

## 가정·남은 일

- NetworkPolicy 시행은 k3s 내장 컨트롤러(kube-router)에 기댄다. 실제로 막히는지는 `check-isolation.sh` 가 접속으로 확인한다.
- 리플레이 캘린더는 체결을 파일의 영업시간으로 오늘 주간장에 분류한다. collector 시계(`clock-start`)는 옮기지 않는다(수신 시각 지연 지표가 틀어진다).
- 디스크 알람 사본(`ReplayNodeDiskUsageHigh`)의 기준은 `up.sh` 때의 노드 사용량 + 1GB 다(F4 용). 노드 디스크는 실데이터와 같은 것이다.
