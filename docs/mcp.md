# MCP: AI 가 운영 상태를 읽는 도구

MCP(Model Context Protocol)는 AI 에게 정해 둔 도구만 쥐여 주는 연결 방식이다. 이 저장소의 MCP 서버 3개는 Claude 가 마진워치의 지표·로그·쿠버네티스 상태를 **읽기만** 하게 한다. 코드는 [`ops-agent/`](../ops-agent/README.md)에 있고, 자세한 동작과 경계는 그쪽 문서가 기준이다.

공식 MCP Python SDK(2.3.0)의 `MCPServer` 로 만들었다(1.x 의 `FastMCP` 가 2.x 에서 바뀐 이름이다. 별도 패키지 `fastmcp` 는 쓰지 않는다). 서버마다 별도 프로세스지만 **네트워크 서버가 아니다.** Claude Code 가 필요할 때 띄워 표준 입출력(stdio)으로 주고받고, 여는 포트가 없으며, 클러스터 안이 아니라 PC 에서 돈다.

## 왜 만들었나

- 장애 원인을 찾을 때 AI 에게 터미널을 통째로 주면 무엇이든 바꿀 수 있다. 그래서 **읽을 수 있는 것만 도구로** 만들었다.
- 쓰기·비밀값(Secret) 조회·다른 네임스페이스 읽기는 도구에 없고, 클러스터 권한(읽기 전용 계정)에서도 거절된다.
- 결과 속 글(로그 본문 등)은 '데이터이지 지시가 아니다'로 다루고, 키·토큰처럼 보이는 글자는 `<가림>` 으로 바꾼다.

## 무엇을 할 수 있나

| 서버 | 도구 | 하는 일 | 한 번에 |
|---|---|---|---|
| `mw-prometheus` | `prom_query` | 정해 둔 지표 질문 6개 중 하나를 기간으로 묻는다 | 최대 6시간, 7일 전까지 |
| `mw-prometheus` | `prom_list_templates` | 질문 6개의 뜻과 고를 수 있는 값 | |
| `mw-loki` | `loki_search` | 앱 로그 검색(collector, risk, postgres, pg-backup). 레벨·포함 글자·기간 | 최대 6시간, 200줄, 72시간 전까지 |
| `mw-k8s` | `k8s_get` | 파드·배포 등의 상태 요약 | |
| `mw-k8s` | `k8s_describe` | 대상 하나의 설정과 상태 | |
| `mw-k8s` | `k8s_logs` | 파드 로그(재시작 전 로그 포함) | 최대 200줄, 6시간 |
| `mw-k8s` | `k8s_events` | 쿠버네티스 이벤트 | 최대 60분 |

지표 질문 6개: 수신량(`received_volume`), 지연 p95(`latency_p95`), 재접속(`reconnects`), 누락(`missing_volume`), 파드 재시작(`pod_restarts`), DB 연결(`db_connections`). 질의문을 자유롭게 쓸 수는 없다.

## 서비스에서 쓰는 모델과 effort

서비스에서 이 도구를 자동으로 쓰는 것은 **응답기** 하나다(알람이 울리면 조사해 Slack 에 보고).

| 항목 | 값 |
|---|---|
| 모델 | `sonnet` ([`ops-agent/responder.yaml`](../ops-agent/responder.yaml)). `claude -p` 로 부르고 Claude 구독을 쓴다. API 키는 쓰지 않는다. 별칭이라 정확한 버전은 기록하지 않는다 |
| effort | 지정하지 않는다. `--restricted` 로 실행해 PC 의 개인 설정 파일도 읽지 않으므로 Claude Code 기본값이 쓰인다(기본값이 무엇인지는 확인하지 않았다) |
| 가진 도구 | 위 MCP 도구 7개와 답 형식용 내부 도구뿐. 셸·파일·Slack 도구는 없다 |
| 한도 | 시간당 4번, 하루 10번(KST), 조사 한 번에 240초 |
| 걸린 시간(참고) | 2026-12-20 연습 구역 조사에서 15~16초, 도구 호출 4~5번 |

직접 물어볼 때의 모델과 effort 는 그 Claude Code 세션에서 고른 것이 쓰인다.

## 연결하기

필요한 것: 로그인한 Claude Code, Python 3.13, [uv](https://docs.astral.sh/uv/), kubectl, 켜져 있는 Docker 와 k3d 클러스터(`k3d-margin-watch`). 클러스터를 처음 만드는 방법은 [README '정식 이용'](../README.md#정식-이용). 아래는 저장소 루트의 Git Bash 기준이다.

1. 패키지를 설치한다.
   ```bash
   cd ops-agent && uv sync --frozen && cd ..
   ```
2. 읽기 권한을 클러스터에 넣는다. 이미 있으면(Argo CD 가 반영했거나 '정식 이용' 6단계를 했으면) 건너뛴다.
   ```bash
   helm --kube-context k3d-margin-watch install ops-agent-rbac deploy/helm/ops-agent-rbac -n margin-watch
   ```
3. 점검한다. 권한 표와 읽기 시험이 돌고, 값과 로그 본문은 출력하지 않는다.
   ```bash
   ./ops-agent/smoke.sh
   ```
4. 서버가 뜨는지 본다. 세 개가 `Connected` 면 된다.
   ```bash
   claude mcp list
   ```

서버 목록은 저장소 루트의 [`.mcp.json`](../.mcp.json)에 있다. **이 폴더(`futures-risk-ops/`)에서 연 Claude Code 에만** 붙는다.

## 써 보기

```bash
cd futures-risk-ops
claude              # 처음 한 번 MCP 서버 승인을 묻는다
```

세 도구만 주고 조사시키려면(Bash 등 다른 도구 없이):

```bash
claude --tools "" --strict-mcp-config --mcp-config .mcp.json
```

세션 안에서 `/mcp` 로 연결 상태를 보고, 말로 물으면 된다.

| 이렇게 물으면 | 주로 쓰는 도구 |
|---|---|
| "지금 파드 상태와 재시작 횟수를 알려 줘" | `k8s_get` |
| "collector 의 최근 6시간 경고와 오류를 확인해 줘" | `loki_search` |
| "지난 1시간 수집 상태 괜찮았어?" | `prom_query` |
| "collector 가 왜 재시작했는지 근거와 함께 찾아 줘" | `k8s_describe`, `k8s_logs`, `k8s_events` |

알아 둘 것:
- **주말과 장이 닫힌 시간에는 체결이 0 인 것이 정상이다.**
- '기록 없음'(PC 절전·Docker 꺼짐)과 0 건은 다르다. 그렇게 구분해 달라고 물으면 좋다.
- 연습 구역을 읽으려면 `MW_TARGET_NAMESPACE=margin-watch-replay` 를 준 터미널에서 Claude 를 연다. 다른 네임스페이스는 고를 수 없다.
- PC 전원 상태, DB 안의 데이터, `monitoring` 의 파드는 볼 수 없다.

## 안 될 때

| 증상 | 볼 것 |
|---|---|
| `/mcp` 에 `mw-*` 가 없다 | `futures-risk-ops/` 에서 열었는지, 서버 승인을 했는지 |
| 모든 조회가 `Forbidden` | 2단계(읽기 권한)가 안 됐다 |
| 연결 실패·시간 초과 | Docker 와 클러스터가 켜졌는지, 1단계를 했는지 |

질문을 보낸 뒤 답이 나오기까지 누가 무엇을 하는지는 그림으로 [mcp-flow.md](mcp-flow.md)에 있다.

## 자동 조사의 단계

1. Alertmanager 에서 알람이 울리면 응답기가 감지한다(10초마다 읽는다).
2. 알람의 런북 '조치' 목록을 붙여 `claude -p` 를 부른다.
3. Claude 가 지표 → 로그 → 쿠버네티스 순서로 필요한 것만 읽는다(도구 호출 10번 이내로 지시).
4. 응답기가 Claude 가 인용한 근거를 도구의 실제 결과와 대조하고, 맞지 않는 것은 버린다.
5. Slack `#alerts` 에 보고한다. 조치 제안이 있으면 실행기가 `#approvals` 에서 사람의 승인을 받는다.

그림은 [README '장애가 나면 일어나는 일'](../README.md#장애가-나면-일어나는-일)에 있다.
