# ③ CollectorReconnectsFrequent: 재접속이 잦음

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- 10분 동안 웹소켓이 끊겼다가 다시 구독까지 된 일이 3번 이상이다. 심각도 warning.
- 계속 실패하는 동안에는 이 숫자가 늘지 않는다(그때는 ① 이 온다).

## 확인 명령

읽기만 한다.

```bash
q 'increase(collector_ws_reconnects_total[10m])'
q 'collector_ws_state == 1'
q 'collector_missing_volume_total'
docker ps --format '{{.Names}} {{.Status}}'
$K -n margin-watch get deploy collector -o jsonpath='{.spec.replicas}{"\n"}'
$K -n margin-watch logs deploy/collector --since=30m | grep -v 'ingest stats' | grep -iE 'disconnect|reconnect|SUBSCRIBE|reject' | tail -20
```

## 조치

1. **다른 곳에서 같은 키로 접속하고 있는지** 본다. KIS 접속은 하나다: compose collector(`docker ps` 에 collector 컨테이너), HTS·다른 프로그램.
2. Wi-Fi·VPN·노트북 이동을 확인한다. 2026-11-18 의 끊김은 노트북을 옮긴 순간이었다.
3. 로그의 거절 메시지에 접속키 이야기가 되풀이되면 collector 를 장 닫힌 시간에 한 번 다시 띄운다. 이어서 ④ 가 오는지 본다.

## 되돌리기

껐던 프로그램을 다시 켤 때는 같은 키로 동시에 붙지 않게 한다. 재시작은 되돌릴 것이 없다.

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
