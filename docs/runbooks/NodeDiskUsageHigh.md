# ⑤ NodeDiskUsageHigh: 디스크 사용량 48GB 초과

`$K`, `q` 는 [README](README.md) 의 준비 명령이다. '미확인' 은 이 PC 에서 돌려 보지 않은 명령이다.

## 증상

- 노드 디스크에서 쓴 양이 48GB(이 프로그램에 할당한 60GB 의 80%)를 넘고 10분 이어졌다. 심각도 warning.
- 1TB 로 보이는 것은 가상 디스크라서 사용률로 보지 않는다. 실제 한계는 PC 의 C: 여유 공간이다. 2026-11-30 실측 약 29GB.

## 확인 명령

읽기만 한다.

```bash
q 'max by (device) (node_filesystem_size_bytes{fstype="ext4"} - node_filesystem_free_bytes{fstype="ext4"}) / 1e9'
df -h /c
docker system df
docker exec k3d-margin-watch-server-0 crictl images
$K get pvc -A
$K -n margin-watch exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d futures_risk_ops -Atc "select pg_size_pretty(pg_database_size(current_database()))"'
q 'prometheus_tsdb_storage_blocks_bytes / 1e6'
```

## 조치

1. 무엇이 큰지 먼저 가린다: Docker 이미지·빌드 캐시, DB, Prometheus, Loki.
2. Docker 빌드 캐시는 지워도 된다: `docker builder prune`(미확인). 쓰지 않는 이미지는 `docker image ls` 로 보고 하나씩 지운다.
3. **하지 않는 것**: PVC 삭제, `docker system prune --volumes`, `docker volume rm`. DB 와 백업이 함께 사라진다.
4. Prometheus 는 8GB 에서 스스로 오래된 것을 지운다. DB 가 크면 보관 방침을 사용자가 정한다(지우지 않는다).

## 되돌리기

지운 빌드 캐시·이미지는 다시 빌드하거나 받으면 된다. 되돌리기용 이미지(직전 태그)는 지우지 않는다.

## 보고 대상

운영자 본인(이 PC 의 주인). 알람은 Slack `#alerts` 로 온다. 조치한 내용은 `docs/ops-log/` 의 그날 파일에 시각·원인·조치를 적는다(키·계좌번호·실제 시세 값은 적지 않는다).
