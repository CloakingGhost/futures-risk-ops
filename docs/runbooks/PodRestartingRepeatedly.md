# ⑦ PodRestartingRepeatedly: 파드 반복 재시작

> **먼저**: 방금 PC 를 켰거나 절전에서 깨웠나? 그렇다면 장애가 아니다(의도된 중지). 시각만 운영 일지에 적고 끝낸다.

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- `margin-watch` 네임스페이스의 컨테이너가 30분에 3번 이상 다시 시작했다. 심각도 critical.
- collector 가 되풀이해 시작하면 접근 토큰 발급이 늘어 KIS 가 이용을 제한할 수 있다. 오래 두지 않는다.
- 알람은 마지막 재시작 뒤에도 30분 동안 울린다. 알람이 울린다고 **지금도** 죽고 있는 것은 아니다. '지금도 되풀이'는 조치 3 의 기준으로 본다.

## 확인 명령

읽기만 한다.

```bash
$K -n margin-watch get pods
$K -n margin-watch describe pod -l app.kubernetes.io/name=collector | grep -A6 -E 'Last State|State:|Events:'
$K -n margin-watch logs deploy/collector --previous --tail=50
$K -n margin-watch get events --sort-by=.lastTimestamp | tail -20
$K -n margin-watch top pod
helm --kube-context k3d-margin-watch -n margin-watch history collector
```

## 조치

1. 마지막 상태(Last State)의 이유를 본다. `OOMKilled` 면 메모리 한도, `Error` 면 `--previous` 로그의 마지막 예외.
2. 방금 배포했다면 되돌린다(아래). 캘린더 오류(`session calendar ...`)면 캘린더와 이미지가 짝이 맞는지 본다: 새 키가 있는 캘린더는 옛 이미지에서, 옛 캘린더는 새 이미지에서 시작하지 못한다.
3. collector 가 **지금도** 스스로 뜨지 못하고(컨테이너가 `Running` 이 아님·`CrashLoopBackOff`, 또는 시작 60초 안에 다시 죽음) 1·2 로 바로 못 고치면 멈춰 둔다: `$K -n margin-watch scale deploy/collector --replicas=0`(미확인). 토큰 발급을 막는 것이 먼저다. 다시 떠서 체결을 받고 있으면 멈추지 않는다(실행기도 마지막 체결이 120초 안이면 거절). 멈춤은 `#approvals` 승인 버튼으로도 되고, 다시 켜기는 사람이 PC 에서 `propose start collector` 로 요청한다.

## 되돌리기

`helm --kube-context k3d-margin-watch -n margin-watch rollback collector <앞 리비전>`(미확인). 규칙도 함께 올렸다면 **규칙(margin-watch-rules, monitoring 네임스페이스)을 먼저** 되돌린다. 멈춰 둔 것은 `--replicas=1` 로 되돌린다(2 이상 금지).

## 고친 기록

- 2026-12-18(U7 1회차 뒤, 사용자 결정 Q5 'D'): 조치 3 의 '계속 되풀이'를 '지금도 스스로 뜨지 못함'으로 정했다. 1회차 F1(밖에서 SIGTERM 3번, 매번 스스로 회복)에서 AI 가 회복을 보고도 알람이 울리는 중이라 멈춤을 제안했고, 실 운영이었다면 승인 한 번에 받고 있던 collector 가 멈췄다(주간장 평균 분당 약 231건 누락). 숫자 근거:
  - 60초: collector 의 시작~준비 시간이 3.3~8.0초(2026-12-12~18 파드 10개, Prometheus `application_ready_time_seconds`)이고, 멈춘 앱을 생존 검사가 끄는 데 30초(10초 × 3번, `deploy/helm/collector` 생존 검사)라 둘을 넘기는 값이다. 1회차 F1 은 종료 사이 약 120초 동안 받았고, I1 은 시작하자마자 죽었다.
  - 120초: 실행기 가드 기준. 실 DB 주간장 12일에서 체결 사이가 120초를 넘은 것은 18번뿐이고(대부분 우리 쪽 중단과 15:34 종가 단일가), 평가 하네스의 '정상' 기준과 같다.

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
