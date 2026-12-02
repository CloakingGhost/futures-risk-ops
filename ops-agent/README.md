# ops-agent

margin-watch 의 운영 상태를 Claude 가 **읽기만** 하는 MCP 서버. 정해 둔 질문 밖의 요청과 쓰기는 코드와 클러스터 권한 양쪽에서 거절된다.

| 서버 | 도구 | 읽는 것 |
|---|---|---|
| `mw-prometheus` | `prom_query`, `prom_list_templates` | Prometheus 의 질문 6개: 수신량, 지연 p95, 재접속, 누락, 파드 재시작, DB 커넥션 |

PC 에서 돈다. Claude Code 가 필요할 때 켜고 끄며(stdio), 밖으로 여는 포트나 밤새 도는 프로세스는 없다.

## 설치와 시험

Python 3.13, [uv](https://docs.astral.sh/uv/), kubectl, 실행 중인 k3d 클러스터(`k3d-margin-watch`)가 필요하다.

```bash
cd ops-agent
uv sync --frozen        # 패키지는 ops-agent/.venv 에만 깔린다
./check.sh              # 시험(클러스터·네트워크 없이, 합성값). 커밋 전 필수
```

## 권한 적용 (한 번)

도구는 관리자 kubeconfig 로 `--as=system:serviceaccount:margin-watch:ops-agent-reader` 를 붙여 부른다. 토큰을 만들거나 저장하지 않는다.
계정과 권한은 차트 하나다. 설치 전에는 모든 조회가 `Forbidden` 인 것이 정상이다. 설치·삭제는 collector·DB 를 재시작하지 않는다.

```bash
helm --kube-context k3d-margin-watch install ops-agent-rbac deploy/helm/ops-agent-rbac -n margin-watch
./ops-agent/smoke.sh                       # 권한 표(yes/no)와 질문 6개. 값은 출력하지 않는다
helm --kube-context k3d-margin-watch uninstall ops-agent-rbac -n margin-watch   # 되돌리기
```

| 할 수 있다 | 할 수 없다 |
|---|---|
| margin-watch 의 pods·로그·events·services·PVC·deployments·replicasets·statefulsets·jobs·cronjobs 를 get·list | Secret·ConfigMap, 만들기·고치기·지우기, exec, port-forward, watch |
| monitoring 의 Prometheus(9090)·Loki(3100) 서비스 프록시를 GET | monitoring 의 파드·로그·다른 서비스, 프록시로 POST·DELETE, 다른 네임스페이스 |

## 코드 쪽 경계

- kubectl 은 `ops_agent/kube.py` 한 곳에서만 부른다. 동사(`get`)·플래그(`--raw`)·`--raw` 경로(`query_range`)는 허용 목록이다.
- PromQL 은 `ops_agent/templates.yaml` 의 고정 문자열이다. 고를 수 있는 값(지연의 `stage`)만 목록에서 치환한다.
- 모르는 인자는 거절한다. SDK 는 조용히 버리므로 미들웨어(`ops_agent/server.py`)가 막는다.
- 기간 1~360분, 끝 시각은 최근 7일 안, 응답의 점은 열마다 60개까지, 열은 16개까지.
- 모든 문자열 출력에서 키·토큰·웹훅 주소·계좌번호처럼 보이는 것을 `<가림>` 으로 바꾼다(`ops_agent/redact.py`).
- 호출마다 stderr 에 한 줄(도구, 인자, 걸린 시간, 행 수).

## 응답 읽는 법

- 각 행은 그 시각에 **끝나는** 구간이다. `null` 은 값 없음(0 이 아니다).
- `status` 가 `no_record` 인 구간은 Prometheus 도 기록하지 않았다(PC 절전·Docker 꺼짐 의심). 0건과 다르다.
- 수신량의 `status`: `receiving`, `no_trades`(구독 중·호가만), `subscribed_but_silent`(구독 중인데 체결·호가 0), `not_subscribed`, `closing_auction`, `session_closed`, `collector_not_scraped`.
- 카운터(수신량·재접속·누락·재시작·지연의 samples)는 `increase()` 대신 30초 간격 누적값의 차이를 더한다. 칸 경계의 증가를 놓치지 않고 소수가 나오지 않는다.

## 한계

- 이 경계는 **MCP 도구만** 막는다. 같은 Claude Code 세션의 Bash 는 여전히 관리자 kubectl 을 쓴다. 조사를 도구로만 시키려면 `claude --tools "" --strict-mcp-config --mcp-config <설정>` 으로 연다.
- 흉내내기는 관리자 자격으로 한다. PC 의 kubeconfig 가 관리자라는 사실은 바뀌지 않는다.
- 가림은 '모양 찾기'라 놓칠 수 있다. 비밀값이 로그에 남지 않게 하는 것이 먼저다.
- 지표는 7일(또는 8GB)만 남는다. 새로 나타난 시리즈의 첫 값(파드가 바뀐 직후 30초 안의 증가)은 세지 못한다.
- 누락 지표는 세션 시작부터 놓친 체결을 세지 못한다. 파드 재시작 지표는 컨테이너 재시작만 세고 파드 교체는 보이지 않는다.
- Day 10 계획의 `FastMCP` 는 SDK v2 에서 `MCPServer` 로 이름이 바뀌었다.
