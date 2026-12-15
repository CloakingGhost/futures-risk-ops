# replayer

저장된 체결 파일을 KIS 형식(H0IFCNT0) 웹소켓 프레임으로 다시 내보낸다(U6). 원래 수신 간격을 배속으로 나눠 보내고, 송출부(웹소켓 서버·지연·끊김·PINGPONG)는 `simulator` 의 것을 그대로 쓴다.
collector 는 시뮬레이터에 붙을 때와 같은 설정으로 붙고 `collector.source=REPLAY` 로 적는다. 클러스터에서는 `deploy/replay/up.sh` 가 리플레이 전용 네임스페이스에 띄운다([../deploy/replay/README.md](../deploy/replay/README.md)).

## 실행

```
./gradlew :replayer:run --args="--replay.file=replayer/src/test/resources/synthetic-small.csv --replay.speed=10 --server.port=18080"
./gradlew :replayer:run --args="--help"
./gradlew :replayer:synthesize --args="--out=/tmp/synthetic.csv.gz --minutes=60 --seed=42"   # 합성 파일
```

처음 구독된 종목 하나에 파일을 재생한다(파일 종목 코드와 다르면 구독 종목으로 바꿔 보내고 알린다). 다른 종목은 아무것도 받지 않는다. 파일 끝에 닿으면 멈추고 그 뒤로는 조용하다(collector 의 수신 공백 알람이 울릴 수 있다).

## 옵션

| 옵션 | 환경변수 | 기본 | 뜻 |
|---|---|---|---|
| `--replay.file` | `REPLAY_FILE` | (필수) | 재생 파일(.csv 또는 .csv.gz) |
| `--replay.speed` | `REPLAY_SPEED` | 1 | 배속. 원래 간격 ÷ 이 값(0.1~1000, 1000 = 기다리지 않음) |
| `--replay.wait-for-file` | `REPLAY_WAIT_FOR_FILE` | false | true 면 파일이 생길 때까지 5초마다 기다린다(클러스터에서 띄운 뒤 넣는다) |
| `--replay.control-host` | `REPLAY_CONTROL_HOST` | 127.0.0.1 | 제어 HTTP 주소 |
| `--replay.control-port` | `REPLAY_CONTROL_PORT` | 0 | 제어 HTTP 포트(0 = 끔) |

나머지 옵션(`--server.*`, `--delay.*`, `--disconnect.*` 등)은 시뮬레이터와 같다(`--help` 아래쪽). `rate.*`·`price.*` 는 쓰지 않는다.

## 제어 HTTP

| 요청 | 뜻 |
|---|---|
| `GET /replay` | 상태 `{"speed":..,"paused":..,"finished":..,"sent":..}` |
| `POST /replay/speed?x=10` | 배속 바꾸기(다음 간격부터) |
| `POST /replay/pause`, `POST /replay/resume` | 일시정지·다시 재생 |

바꾸는 경로도 GET 을 받는다. 다른 경로·값은 404·400. 클러스터에서는 파드 안 127.0.0.1 에만 열고 `kubectl exec` 로 부른다(`deploy/replay/README.md` '배속 바꾸기').

## 파일 형식

```
# synthetic                      ← 합성 파일만. 저장소의 파일은 모두 이 줄로 시작한다(시험이 확인)
# symbol=A01703                  ← 선택
received_ms,bsop_hour,price,qty,acc_volume,open_interest,theoretical_price,market_basis,disparity_rate
1000000000000,090000,400.05,2,2,100,400.10,0.27,0.02
```

- `received_ms` 는 수신 시각(epoch 밀리초)이고 오름차순이어야 한다. 간격만 쓰고 절대 시각은 쓰지 않는다.
- 이론가·베이시스·괴리율은 비어 있어도 된다(V6 이전 행).
- collector 가 읽는 9개 필드는 파일 값 그대로다. 나머지 필드(시가·고가·저가는 재생 중 계산, 호가·체결 건수는 0, 전일 종가는 첫 체결 가격)는 collector 가 읽지 않는 값이다(가정).
- 실제 체결로 만든 파일은 저장소 밖 `margin-watch/local-data/replay/` 에만 둔다(절대 규칙 3, `deploy/replay/export-session.sh`).
