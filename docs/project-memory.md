# 프로젝트 메모리 요약

2026-12-18 기준. 2026-11-01 에 claude.ai 프로젝트 "마진워치"의 메모리를 옮겨 시작했다. 이 파일은 `CLAUDE.md` 에서 `@` 로 불러와 세션마다 읽힌다. 그래서 짧게 두고, 자세한 내용은 아래 `docs/history/` 파일에 나눴다. 그 파일들은 필요할 때만 읽는다.

## 목표

KIS API 로 코스피200 선물·옵션을 다루는 개인 개발자용 셀프 호스팅 오픈소스. 실시간 수집, 증거금·마진콜 계산, 대시보드·알람, 사람이 승인해야 움직이는 AI 원인 분석 에이전트. v0.1 은 선물만(옵션 제외, 사용자 결정).

## 지금 어디까지 왔나

| 개발일 | 상태 | 자세히 |
|---|---|---|
| Day 0 | 완료, PR 1 병합(2026-10-26) | [day0-2.md](history/day0-2.md) |
| Day 1 | PR 2 병합 | [day0-2.md](history/day0-2.md) |
| Day 2 | PR 3 병합(2026-10-29) | [day0-2.md](history/day0-2.md) |
| Day 3 | PR #5 병합(2026-10-30) | [day3.md](history/day3.md) |
| Day 4 | PR #6·#7 병합(2026-10-30) | [day4.md](history/day4.md) |
| Day 5 | 개발 없음(주말·강사 교육일). 카드 목표인 포트폴리오·이력서는 사용자 몫 | |
| Day 6 | 개발 없음(주말·강사 교육일). 카드 목표인 포트폴리오·이력서는 사용자 몫 | |
| Day 7 | 완료, PR #9·#10 병합(2026-11-19). KIS 일봉 수집, k3d·Helm 차트, 야간 마감 체결 분류 수정 | [day7.md](history/day7.md) |
| Day 8 | 완료, PR #12·#13 병합(2026-11-21). PostgreSQL 차트, Secret 스크립트, 클러스터 전환(11/19 14:24) | [day8-day9.md](history/day8-day9.md) |
| Day 9 | 완료, PR #14~#17 병합(2026-11-21). 모니터링, 알람 8개(Slack), 대시보드 4종, 로그 수집 | [day8-day9.md](history/day8-day9.md) |
| U1 | 완료, PR #20·#21·#22 병합(2026-12-01). 알람 오탐 수정·알람 시험·런북·백업과 복원 | [open-items.md](history/open-items.md), `docs/ops-log/2026-11-30-u1-*`·`2026-12-0*-u1-*` |
| U2 | 완료, PR #24·#25·#26 병합(2026-12-02). Claude 가 지표·로그·파드 상태를 읽기만 하는 MCP 3종 | [../ops-agent/README.md](../ops-agent/README.md), [ai-log](ai-log/2026-12-02-u2-mcp-compare.md) |
| U3 | 완료, PR #28·#30~#33 병합(2026-12-03~12-04). CI·필수 검사·GHCR·태그 PR, Argo CD 설치·인수(12/4 18:34~18:51, 사용자 결정으로 야간장 중). 남은 확인은 open-items | [ci.md](ci.md), [deploy-argocd.md](deploy-argocd.md), [portfolio/week2.md](portfolio/week2.md) |
| U4 | 완료, PR #35·#36·#37·#39 와 기록 PR(2026-12-11~12-12). 알람이 울리면 Claude 가 MCP 읽기 도구만으로 조사해 `#alerts` 에 보고하는 응답기, 예약 작업 `mw-responder`. 시험 알람 첫 보고 약 35초 | [../ops-agent/README.md](../ops-agent/README.md), [ops-log](ops-log/2026-12-12-u4-responder.md), [ai-log](ai-log/2026-12-12-u4-responder-drills.md) |
| U5 | 완료, PR #42~#48 과 기록 PR(2026-12-13~12-15). 응답기가 런북 조치 하나를 제안하고, 사람이 Slack `#approvals` 버튼이나 PC CLI 로 승인한 요청만 실행기(`mw-actions`)가 쓰기 계정으로 실행, 해시 체인 감사 로그. 실제 risk 재시작 승인 → 확인 32초, 승인 없는 실행 0 | [../ops-agent/README.md](../ops-agent/README.md), [ops-log](ops-log/2026-12-15-u5-actions.md), [portfolio/week3.md](portfolio/week3.md) |
| U7·U8 | 완료, PR #60 병합(2026-12-19). 2회차(12/19, F1·F3·E1·E3, 사람 입력): 4종 모두 맞음, 1·2회차를 합친 9종에서 B1~B7 모두 합격(F6 미룸). 이하 1회차: 사고 10종 평가 하네스(`chaos/eval`), 새 주입 3종, 보고에 구분·런북 단계, 리플레이에서 바깥 세계 숨김. 1회차 9종(실제 11/23 세션): 탐지·첫 보고·원인 1순위·3순위 안·승인 없는 변경 합격, 런북 단계 7/9(불합격), 구분 9/9(E3 '모름'을 사용자가 맞음으로 판정). 같은 날 런북 ②·⑦, 응답기 규칙 9·10, 실행기 멈춤 가드를 고침. F6 미룸 | [ops-log](ops-log/2026-12-18-u7-eval.md), [../chaos/eval/README.md](../chaos/eval/README.md) |
| U6 | 구현 PR #52·#53·#54 병합(2026-12-15), 연습(2026-12-16). 리플레이어·연습 구역 `margin-watch-replay`·장애 주입 6종·응답기 리플레이 모드. F1~F5 알람·보고, F6 는 파일이 짧아 미달. 섞임 없음, 단 클러스터가 NetworkPolicy 를 시행하지 않음(open-items) | [ops-log](ops-log/2026-12-16-u6-replay-chaos.md), [ai-log](ai-log/2026-12-16-u6-replay-responder.md), [../chaos/README.md](../chaos/README.md) |

지금은 Day 10~20 을 날짜가 아니라 묶음 U1~U9 순서로 진행한다(사용자 결정, 2026-11-21). U1~U7 을 진행했다(F6 는 실제 데이터가 쌓일 때까지 미룸, 2026-12-18 사용자 지시).

(지난 결정, 2026-11-01. Day 5·6 은 개발이 없는 날이라 지금은 따르지 않는다.) 일정상 2026-11-01 은 Day 6 를 시작할 날이지만, 밀린 Day 5 까지 포함해서 작업한다(사용자 결정, 2026-11-01). Day 5 를 먼저 끝내고 Day 6 로 넘어간다.

작업 폴더: VSCode 는 `margin-watch/` 를 연다. 소스와 GitHub 대상은 `margin-watch/futures-risk-ops/` 하나다.

## 꼭 기억할 결정

- 저장소 `CloakingGhost/futures-risk-ops` 는 공개로 둔다(사용자 결정).
- 옵션은 v0.1 에서 뺐다. 선물 먼저.
- 베이시스는 지수를 따로 받지 않고 체결 메시지(H0IFCNT0/H0MFCNT0) 12~14번 필드로 푼다. 체결 조회 TR 은 쓰지 않는다(이름에 '주문'이 있어 절대 규칙 1 과 부딪힘).
- compose 기본은 DB·collector·risk 3개이고 KIS 모의투자에 붙는다. 시뮬레이터는 `--profile sim` 으로 테스트·데모·장애 실험 때만 띄운다.
- 알람은 8개를 유지한다. 종가 단일가는 시각이 아니라 collector 가 세션 캘린더로 계산한 `collector_closing_auction` 으로 뺀다. 디스크 알람은 이 프로그램 할당 60GB 의 80%(48GB)(사용자 결정 2026-11-30).
- 백업은 매일 06:30 CronJob(클러스터 7개) + 16:15 Windows 예약 작업으로 PC 복사(30개). 복원 연습은 `restore-check` 네임스페이스에서만 한다. 절전 때문에 늦는 것은 상시 서버 전제로 고치지 않는다(사용자 결정 2026-12-02).
- AI 의 운영 조사는 읽기만 한다(U2, 2026-12-02): PC 에서 도는 MCP, 전용 읽기 계정을 `--as` 로 흉내내기, margin-watch 네임스페이스만, 쓰기·Secret 도구를 만들지 않는다.
- 배포(U3, 사용자 결정 2026-12-03·12-04): main 병합은 CI `ci` 녹색이 필수. 이미지는 GHCR **공개** 패키지(커밋 SHA 태그, `latest` 없음, 공개는 되돌릴 수 없음), 클러스터에 GitHub 토큰을 두지 않는다. release 가 연 태그 PR 을 사람이 병합하는 것이 배포 승인이다. Argo CD v3.4 core 가 장 닫힌 창(평일 06:15~08:30·16:05~17:45, 주말)에만 반영하고, **collector 는 수동 동기화만** 한다. helm 으로 직접 upgrade 하지 않는다.
- AI 응답기(U4, 사용자 결정 2026-12-04·12-11): 보고는 기존 `#alerts` 에, 웹훅은 `.env` 의 `SLACK_AI_WEBHOOK` 을 예약 작업 래퍼가 그 한 줄만 넘긴다. 모델은 구독(`claude -p`), MCP 읽기 도구 7개만, 조치 없음(U5). 시간당 4·하루 10 상한. AI 보고는 참고이고 기준은 런북이다. 합성 비밀값에는 `FAKE` 를 넣는다(gitleaks 예외).
- 조치 실행(U5, 사용자 결정 2026-12-13·12-15): 허용 조치는 risk·collector 재시작과 collector 레플리카 0↔1 뿐이고 늘리려면 사용자 결정. 승인은 Slack 버튼(승인자 멤버 ID·채널·메시지 확인) 또는 PC CLI, 10분 만료·한 번만, 긴급 중단 해제는 PC 만. collector 조치는 2026-12-15 사용자 결정으로 켰다(S10 은 장 닫힌 16:10~17:45). Docker 자동 시작은 끈다(PC 가 느려짐, 2026-12-15): 재부팅 뒤 클러스터는 사람이 띄운다. Windows Update 는 완전히 멈춘다(관리자 스크립트, 저장소 밖). Slack 앱 토큰은 회전형이라 실행기가 갱신하고 새 토큰 쌍만 예외로 `%LOCALAPPDATA%` 파일에 쓴다. Slack 을 눌러야 하는 시험은 요청을 올리기 전에 사용자 확인을 받는다.
- U7 평가(사용자 결정 2026-12-16·12-18): 사고 10종(내부 5·외부 5), 대응 시간은 알람부터 1시간, 결과보고서·중간보고서는 AI 초안·사람 확정, 평가는 수동 실행. 실제 쌓인 체결로 평가하고 결과 원문은 저장소 밖, 저장소에는 숫자만. 실 collector 가 0 대일 때만 장중 주입. 응답기 상한은 그대로(못 하면 다음 날). 채워 넣기 데이터로 시험하지 않는다.
- 수집 멈춤 알람(사용자 결정 2026-12-19): 알람 ① 이 '체결을 한 번도 못 받음'과 'collector 0대'도 본다(알람 8개 유지). 0대면 AI 가 되살림을 제안하고 사람이 승인한다(자동 실행 없음). PC·Docker 꺼짐은 사용자가 직접 관리, 지표 없음·0 초기화는 지금대로.
- 증거금률은 상품마다 다르고 KRX 가 매월 조정한다. 코스피200 선물은 2026-10 기준 위탁 21.750%, 유지 14.50%. 주식선물(SK하이닉스, 삼성전자 등)은 나중에 추가 예정. [margin-rates.md](history/margin-rates.md)

## 상세 파일 목록

| 파일 | 내용 |
|---|---|
| [history/day0-2.md](history/day0-2.md) | Day 0~2 진행, PR 1~3 |
| [history/day3.md](history/day3.md) | 근월물·롤오버 설계, PR 5·6 → #5, 지표 |
| [history/day4.md](history/day4.md) | 리스크 계산·API, Docker compose, PR #6·#7, 계획 문서 수정 |
| [history/kis-findings.md](history/kis-findings.md) | KIS TR·종목코드·마스터 파일에 대해 확인한 것과 가정 |
| [history/market-calendar.md](history/market-calendar.md) | 만기일, 야간장 거래일, 휴장일, 수능일 |
| [history/margin-rates.md](history/margin-rates.md) | 증거금률과 변경 이력 |
| [history/environment.md](history/environment.md) | Windows·줄바꿈·Git Bash·Docker 29·Testcontainers |
| [history/research.md](history/research.md) | 문제 사례 조사와 순위 |
| [history/open-items.md](history/open-items.md) | 남은 일과 확인 안 된 가정 |
