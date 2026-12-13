# ⑦ PodRestartingRepeatedly: 파드 반복 재시작

> **먼저**: 방금 PC 를 켰거나 절전에서 깨웠나? 그렇다면 장애가 아니다(의도된 중지). 시각만 운영 일지에 적고 끝낸다.

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- `margin-watch` 네임스페이스의 컨테이너가 30분에 3번 이상 다시 시작했다. 심각도 critical.
- collector 가 되풀이해 시작하면 접근 토큰 발급이 늘어 KIS 가 이용을 제한할 수 있다. 오래 두지 않는다.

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
3. 원인을 모르고 collector 가 계속 되풀이되면 멈춰 둔다: `$K -n margin-watch scale deploy/collector --replicas=0`(미확인). 토큰 발급을 막는 것이 먼저다. collector 멈춤은 `#approvals` 의 승인 버튼으로도 할 수 있다(collector 조치가 켜진 뒤, [README](README.md) 'AI 제안 조치 승인'). 되살리기(레플리카 1)는 사람이 PC 에서 `propose start collector` 로 요청한다.

## 되돌리기

`helm --kube-context k3d-margin-watch -n margin-watch rollback collector <앞 리비전>`(미확인). 규칙도 함께 올렸다면 **규칙(margin-watch-rules, monitoring 네임스페이스)을 먼저** 되돌린다. 멈춰 둔 것은 `--replicas=1` 로 되돌린다(2 이상 금지).

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
