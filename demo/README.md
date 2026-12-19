# demo — 장애 대응 데모 화면

버튼 하나로 **장애 주입 → 알람 → AI 조사 보고 → 조치 제안·승인 → 복구 → 평가 점수**가 한 화면에서 차례로 채워지는 것을 보여 준다.
연습 구역(`margin-watch-replay`, [../deploy/replay/README.md](../deploy/replay/README.md))에만 붙고, **합성 데이터**만 보여 준다.

```
./demo/run.sh --fake      # 클러스터 없이 화면 흐름만(지어낸 값, 화면에도 그렇게 적힌다)
./demo/run.sh             # 연습 구역에 붙기 → http://127.0.0.1:18095/
```

## 지키는 것

| 무엇 | 어떻게 |
|---|---|
| 장애 주입 | `chaos/` 스크립트만 부른다. 다른 네임스페이스(종료 2)·장 열림(3)·판단 못 함(4)의 거절을 그대로 보여 주고, 건너뛰는 옵션이 없다 |
| 실제 시세 | 리플레이어 시작 로그에 `(synthetic)` 이 없으면 가격·알람·AI 보고·점수를 숨기고 버튼을 잠근다 |
| 지난 회차 표 | 저장소 밖 `docs/eval/` 의 결과에서 정해 둔 숫자와 판정만 읽는다. AI 보고 본문·원인 문장은 옮기지 않는다 |
| 승인 요청 | 언제나 시험(`--drill`, 서버가 검사만 하고 저장하지 않음)이다. 사람이 버튼을 눌러 만들고, 응답기는 지금처럼 제안을 넘기지 않는다 |
| 접속 | 127.0.0.1 에만 연다. Host·Origin 과, 실행할 때마다 새로 만드는 토큰을 확인한다 |

## 파일

| 파일 | 내용 |
|---|---|
| `pipeline.py` | 계산만: 여섯 단계, 보고 글 나누기, 점수, 가격 선. 채점은 `chaos/eval/eval.py` 의 `score()` 그대로 |
| `world.py` | 바깥을 만지는 곳: 연습 구역 읽기, `chaos/` 스크립트, 시험 승인 요청. `FakeWorld` 는 화면 시험용 |
| `engine.py` | 버튼을 받아들일지 판단하고 3초마다 읽어 단계를 진행한다. 30초 동안 화면을 안 보고 진행 중인 실행도 없으면 읽지 않는다 |
| `server.py`, `static/index.html` | HTTP 서버(파이썬 표준 라이브러리)와 화면 한 장 |
| `test-demo.sh`, `tests/` | 시험(CI `ops-agent` 잡) |

새 패키지는 없다(`ops-agent` 의 uv 환경을 빌린다). 수집 상태·지연 그래프는 Grafana 를 새 탭으로 연다.

## 준비

1. 장이 닫힌 때인지 본다(평일 15:45~17:40·06:00~08:25, 주말·휴장일).
2. 실 collector 와 Grafana 가 1대인지 본다(`kubectl --context k3d-margin-watch get deploy -A`). collector 가 0대면 '이미 멈춤'이라 시험 승인이 거절되고, Grafana 가 0대면 포트를 열어도 링크가 안 열린다.
3. AI 보고는 실 보고와 같은 `#alerts` 에 `[연습용]` 을 붙여 올라간다(`.env` 의 `SLACK_AI_WEBHOOK`). 없으면 화면에만 나온다.
4. U7 평가 중에는 쓰지 않는다. 시험 승인 요청이 실행기 감사 로그에 줄을 더하는데, 평가가 그 줄 수를 센다.

```
./deploy/replay/up.sh --data synthetic --build
./deploy/replay/check-isolation.sh
powershell -File ops-agent\run-responder.ps1 -Replay          # 다른 창. 작업 공간에서 띄우면 -EnvFile <원 체크아웃 .env>
kubectl --context k3d-margin-watch -n monitoring port-forward svc/kube-prometheus-stack-grafana 3000:80   # 다른 창
./demo/run.sh
```

- `check-isolation.sh` 는 띄운 직후 'no replay collector metrics' 로 실패한다. Prometheus 가 새 대상을 읽기까지 1~2분 걸린다. 통과한 뒤에 장애를 넣는다.
- I1 뒤의 `--after` 에서는 `TargetDown` 이 실패로 나올 수 있다. 죽어 있던 연습 collector 를 본 기본 알람이고 Slack 으로 가지 않는다(수신자 `null`).
- Grafana 는 로그인이 필요하다. 녹화 전에 로그인해 둔다.

합성 파일은 60분짜리다. 끝나면 체결이 멈춰 다른 알람이 울리므로 띄운 뒤 바로 시작한다.

## 3분 녹화 순서

| 영상 | 장면 |
|---|---|
| 0:00~0:20 | '합성 데이터 확인됨' 표시와 가격 선 |
| 0:20~0:50 | [I1] 누르기 → 가격 선이 끊김 → Grafana 탭 잠깐 |
| 0:50~1:10 | 알람. 기다린 구간은 잘라 내고 화면의 시계와 걸린 시간을 보여 준다 |
| 1:10~1:45 | AI 보고(Slack `#alerts` 에도 `[연습용]` 보고) |
| 1:45~2:15 | [Slack 으로 승인 요청(시험)] → Slack `#approvals` 에서 승인 → 화면 '승인됨' |
| 2:15~2:35 | [설정 복구하기] → 가격 선이 다시 이어짐 |
| 2:35~3:00 | 이번 점수, 지난 회차 표 |

I1 에서 주입부터 알람까지 138초, 알람부터 보고까지 64초, [설정 복구하기]를 누른 뒤 새 체결까지 약 7초였다(2026-12-19 리허설 한 번. U7 1회차는 152초·47.5초). 다시 찍으려면 알람 ⑦ 이 꺼질 때까지 최대 30분을 기다린다.

## 끝내기

`Ctrl+C` 로 화면을 끄고 `check-isolation.sh --after` → `run-responder.ps1 -Replay -Stop` → `down.sh`.
장애를 넣은 채 화면을 껐으면 `./chaos/config-break.sh --revert`(I1) 또는 `./chaos/ws-kill.sh --revert`(F5).

## 한계

- 되돌리기 전에 화면을 다시 켜면 앞 실행을 기억하지 못한다(위 명령으로 되돌린다).
- 승인한 조치(collector 멈춤)는 시험이라 실행되지 않는다. 연습 구역의 복구는 '설정 복구하기'다.
- AI 가 조치를 제안하지 않으면 승인 단계는 건너뛴다. 화면이 제안을 만들어 내지 않는다.
- 응답기는 시간당 4번·하루 10번까지만 조사한다. 상한이면 버튼을 잠근다.
- 실 collector 를 0대로 내리면 장중에도 주입된다(2026-12-18 사용자 결정, `chaos/lib.sh`). 화면이 더한 예외는 아니다.
- 복구 판정은 '되돌린 뒤 risk API 에 새 체결이 보이고 창이 없는 알람이 꺼짐'이다. 재시작·재접속·누락 알람은 창(10~30분)이 지나야 꺼져서 뺐다.
