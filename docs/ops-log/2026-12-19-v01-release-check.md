# 2026-12-19 (토) v0.1 출시 전 점검과 당일 배포

[release-checklist.md](../release-checklist.md) 의 항목 가운데 태그 전에 미리 볼 수 있는 것을 확인했다. 태그를 다는 커밋에서 '시험과 CI' 는 다시 본다.

## 당일 배포

| 시각(KST) | 일 |
|---|---|
| 17:29 | 태그 PR #62(collector·risk `ae23d42`)와 PR #63(알람 ① 두 경우 추가, 0대면 AI 되살림 제안) 병합 |
| 17:31 | 알람 규칙(`margin-watch-rules`)과 risk 가 Argo CD 로 반영된 것 확인 |
| 17:3x | collector 수동 동기화, `ae23d42` 로 1/1, 10분 로그에 WARN·ERROR 0건 |

남은 것: 태그 PR #64(risk `1bc9425`, 내용 변화는 설정 파일 주석), 응답기·실행기 다시 띄우기, 0대 알람 → 승인 → 켜짐 확인.

## 점검 결과

| 항목 | 방법 | 결과 |
|---|---|---|
| 이력의 데이터 파일 | 전체 브랜치 이력에서 csv·gz·dump 등 확장자 검색 | `replayer/src/test/resources/synthetic-small.csv` 하나(첫 줄 `# synthetic`) |
| 개인 경로·이메일·Slack ID | 추적 중인 파일 패턴 검색 | 없음 |
| 계좌번호 모양(8자리-2자리) | 같음 | 시험 코드의 합성값 `12345678-01` 뿐. 문서의 계좌번호는 사용자가 확인(보고) |
| 문서의 가격 | 200.00~999.99, 네 자리 가격 모양 검색 | 합성값뿐(README·risk-api 의 입력 예시, 시뮬레이터 출력, 형식 예시) |
| `.trivyignore` | 만료일 | 2건, 2027-01-31 |
| main CI | `1bc9425` | `ci`·`secrets` 성공(`ingest-repeat` 건너뜀) |
| 마지막 리플레이 뒤 코드 | `git log --since=2026-12-17 -- collector/src db/src replayer/src` | 시험 코드 1건뿐 |
| DB 구조 | `git diff e6ec0c8..main -- db/` | 변경 없음 |
| PC 의 백업 | `pull-backups.log` | 2026-12-19 16:15 복사, sha256 일치 |

패턴 검색은 모양이 맞는 것만 찾는다. 다른 모양으로 적힌 값은 놓칠 수 있다.

## 로컬 사용 안내 확인

[local-guide.md](../local-guide.md) 를 쓰면서 GitHub 에서 새로 받아(`1bc9425`) Windows 11 에서 돌렸다. 내 PC 의 기존 컨테이너·볼륨과 겹치지 않게 프로젝트 이름과 컨테이너 이름만 바꿨고, 끝나고 지웠다.

| 확인 | 결과 |
|---|---|
| `up -d --build --wait` | 52초에 4개 정상(이미지·의존성 캐시가 있는 PC) |
| `basis`·`simulate`·`open-interest`·swagger·metrics | 모두 200 (Git Bash), `basis`·`simulate` 는 Windows PowerShell 5.1 명령도 확인 |
| 메모리(시작 직후) | risk 235MiB, collector 230MiB, postgres 80MiB, simulator 66MiB |
| ZIP 으로 받기 | `gradlew` 줄바꿈 LF·실행 권한 정상, 이미지 빌드 성공(내용이 clone 과 같아 캐시 사용) |
| 키 없이 실제 시세 설정 | collector 가 `KIS_APP_KEY` 이름을 알리며 종료 |
| 백업 명령 | `pg_dump` → `local-data/` 로 복사 성공 |

확인하지 않은 것: 실제 KIS 키로 compose 실행, 캐시가 없는 첫 빌드 시간(Codespaces 약 10분은 README 절차), macOS·ARM PC.
