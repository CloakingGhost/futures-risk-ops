# 내 PC 에서 쓰기

GitHub 에서 받아 자기 PC 에서 돌리는 방법이다. 서버를 빌려 띄워 주는 서비스는 없다. 자기 PC 에서 자기 키로만 쓴다.

- 할 수 있는 것: 코스피200 선물 시세 수집(PostgreSQL 에 저장), 가상 포지션의 증거금·마진콜 계산 API.
- 할 수 없는 것: 주문(코드가 없다), 계좌 연동, 매수·매도 판단. 옵션은 다루지 않는다. 면책은 [README](../README.md#면책).

처음에는 **KIS 계정 없이 가짜 시세**(시뮬레이터)로 돌려 보고, 잘 되면 실제 시세로 바꾼다.

## 0. 준비물

| 필요한 것 | 비고 |
|---|---|
| Docker Desktop(Windows·macOS) 또는 Docker Engine + Compose(Linux) | 켜져 있어야 한다. 빌드와 실행이 모두 컨테이너 안에서 일어나 JDK 는 설치하지 않아도 된다 |
| Git | ZIP 으로 받으면 없어도 된다 |
| 인터넷 | 첫 빌드 때 이미지와 라이브러리를 내려받는다 |

- 메모리: 가짜 시세로 띄운 직후 컨테이너 4개가 합쳐 약 0.6GB 를 썼다(2026-12-19, Windows 11 에서 측정). 빌드하는 동안은 더 쓴다(재지 않았다).
- 디스크: 앱 이미지가 하나에 0.4~0.6GB, PostgreSQL 이미지가 약 0.6GB 다(겹치는 부분이 있다). 여기에 빌드 캐시와 쌓이는 시세가 더해진다.
- 첫 빌드 시간: 빈 환경(GitHub Codespaces)에서 README 를 따라 약 10분 걸렸다(2026-12-19). PC 와 인터넷에 따라 다르다.
- 확인한 환경: x86-64 의 Windows 11 과 Linux(Codespaces). **ARM PC(애플 실리콘 등)와 macOS 에서는 확인하지 않았다.** 이미지를 PC 에서 직접 빌드하므로 될 수 있지만 보장하지 않는다.

## 1. 받기

```bash
git clone https://github.com/CloakingGhost/futures-risk-ops.git
cd futures-risk-ops
```

Git 이 없으면 GitHub 저장소 화면의 **Code → Download ZIP** 으로 받아 압축을 풀고 그 폴더에서 터미널을 연다. ZIP 으로 받으면 새 버전은 다시 받아야 한다.

이 아래 명령은 모두 이 폴더에서 실행한다. Windows 에서는 **PowerShell** 또는 **Git Bash** 를 쓴다.

## 2. 설정 파일(.env) 만들기

`.env` 는 비밀번호와 키를 적는 파일이다. git 에 올라가지 않는다(`.gitignore`). 아래는 가짜 시세용이고, DB 비밀번호는 무작위로 만든다. 이미 있으면 덮어쓰지 않는다.

**PowerShell**

```powershell
if (-not (Test-Path .env)) {
  $pw = [guid]::NewGuid().ToString('N')
  "POSTGRES_USER=margin", "POSTGRES_PASSWORD=$pw", "COLLECTOR_PROFILE=default", "RISK_SOURCE=SIMULATOR" | Set-Content -Encoding ascii .env
}
```

**Git Bash · Linux · macOS**

```bash
[ -f .env ] || printf 'POSTGRES_USER=margin\nPOSTGRES_PASSWORD=%s\nCOLLECTOR_PROFILE=default\nRISK_SOURCE=SIMULATOR\n' "$(openssl rand -hex 16)" > .env
```

## 3. 띄우기

```bash
docker compose --profile app --profile sim up -d --build --wait
```

`postgres`(DB), `simulator`(가짜 시세), `collector`(수집), `risk`(계산 API) 네 개가 뜬다. 모두 `Healthy` 가 되면 끝난다. 상태는 `docker compose --profile app --profile sim ps` 로 본다.

## 4. 써 보기

API 는 이 PC 에서만 열린다(`127.0.0.1`). 화면으로 눌러 보려면 브라우저에서 <http://127.0.0.1:8082/swagger-ui.html> 을 연다.

**PowerShell**

```powershell
# 최신 시세와 베이시스(선물 가격과 현물 지수의 차이)
Invoke-RestMethod http://127.0.0.1:8082/api/risk/basis

# 가상 포지션: 400.00 에 1계약 매수, 예탁금 3천만 원
$body = '{"side":"LONG","contracts":1,"basePrice":400.00,"deposit":30000000}'
Invoke-RestMethod -Method Post http://127.0.0.1:8082/api/risk/margin/simulate -ContentType 'application/json' -Body $body
```

**Git Bash · Linux · macOS**

```bash
curl http://127.0.0.1:8082/api/risk/basis
curl -s -X POST http://127.0.0.1:8082/api/risk/margin/simulate -H 'Content-Type: application/json' \
  -d '{"side":"LONG","contracts":1,"basePrice":400.00,"deposit":30000000}'
```

응답의 `initialMargin` 은 위탁증거금, `maintenanceMargin` 은 유지증거금, `marginCall` 은 마진콜 여부, `marginCallPrice` 는 마진콜이 나는 가격이다. 입력 항목은 [risk-api.md](risk-api.md), 계산 방법은 [margin-cases.md](margin-cases.md).

쌓인 데이터와 로그 보기:

```bash
docker compose exec postgres psql -U margin -d futures_risk_ops -c "select source, count(*) from tick_trade group by 1"
docker compose --profile app logs -f collector     # 끝내기 Ctrl+C
```

## 5. 끄기 · 다시 켜기 · 지우기 · 새 버전

| 하고 싶은 것 | 명령 |
|---|---|
| 끄기(데이터는 남는다) | `docker compose --profile app --profile sim down` |
| 다시 켜기 | `docker compose --profile app --profile sim up -d --wait` |
| 데이터까지 지우기 | `docker compose --profile app --profile sim down -v` |
| 새 버전 받기 | `git pull` 뒤 `docker compose --profile app --profile sim up -d --build --wait` |

설정 파일을 직접 고쳐 두었다면 `git pull` 이 충돌할 수 있다. 고친 내용을 적어 두고 받는다.

## 6. 실제 시세(KIS)로 바꾸기

> 이 절의 절차는 만든 사람의 환경(k3d)에서 쓰는 설정과 같지만, **이 가이드를 쓰면서 compose 로 실제 키를 넣어 다시 돌려 보지는 않았다.** 키를 넣지 않았을 때의 오류만 확인했다.

1. 한국투자증권 계좌를 만들고 [KIS Developers](https://apiportal.koreainvestment.com) 에서 Open API 를 신청해 앱키·앱시크릿을 받는다.
2. 가짜 시세를 먼저 끈다: `docker compose --profile app --profile sim down`
3. `.env` 를 고친다. 값은 다른 곳에 붙여 넣거나 공유하지 않는다.

   ```
   KIS_APP_KEY=<내 앱키>
   KIS_APP_SECRET=<내 앱시크릿>
   COLLECTOR_PROFILE=
   RISK_SOURCE=
   ```

4. 시뮬레이터 없이 띄운다: `docker compose --profile app up -d --build --wait`

알아 둘 것:

- collector 는 **장 시간에만** KIS 에 붙는다(주간 08:45~15:45, 야간 18:00~06:00, 접속은 1분 먼저). 첫 체결이 들어오기 전에는 `/api/risk/basis` 가 404 다.
- **같은 키로 collector 를 두 개 띄우지 않는다.** 접속이 충돌한다.
- KIS 접근 토큰은 하루 한 번 발급이 원칙이다. collector 를 자주 다시 띄우지 않는다.
- 모의투자 키를 쓰려면 `KIS_PAPER_APP_KEY`, `KIS_PAPER_APP_SECRET` 을 넣고 `COLLECTOR_PROFILE=kis-paper`, `RISK_SOURCE=KIS_PAPER` 로 둔다.
- 주문 기능이 없고 계좌번호는 어디서도 읽지 않는다.
- **받은 시세는 본인만 쓴다.** 다시 보여주거나 나눠 주지 않는다(KIS 이용 조건). 시세가 든 파일이나 화면을 올리지 않는다.

## 7. 직접 챙겨야 하는 것

자동으로 바뀌지 않는다. 챙기지 않으면 계산이 틀리거나 수집이 어긋난다.

| 무엇 | 언제 | 어디 |
|---|---|---|
| **증거금률** | 매달 첫 거래일. 증권사 안내의 값과 비교 | `risk/src/main/resources/application.yml` 의 `initial-rate`·`maintenance-rate` |
| **휴장일** | 해마다. **지금은 2027-01-01 까지만 적혀 있다.** 2027년 휴장일을 KRX 공지로 확인해 더해야 한다 | `config/session-calendar.yaml` |
| **특수 개장**(수능일 등) | 공지가 날 때 | 같은 파일의 `overrides` |
| **백업** | 쌓인 데이터가 아까워지기 전에. compose 에는 자동 백업이 없다 | 아래 |

파일을 고친 뒤에는 `--build` 를 붙여 다시 띄워야 반영된다. 증거금률·휴장일 값은 만든 사람이 확인한 것이며 정확함을 보장하지 않는다.

백업(PowerShell·Git Bash 공통이지만, Git Bash 는 `/tmp` 경로를 바꿔 버리므로 먼저 `export MSYS_NO_PATHCONV=1` 을 실행한다):

```bash
mkdir local-data                     # 이미 있으면 그대로. git 에 올라가지 않는 폴더다
docker compose exec postgres pg_dump -U margin -Fc -f /tmp/backup.dump futures_risk_ops
docker compose cp postgres:/tmp/backup.dump local-data/backup.dump
```

## 8. 안 될 때

| 증상 | 원인과 해결 |
|---|---|
| `POSTGRES_USER 를 .env 에 넣는다` | `.env` 가 없거나 비었다. 2번을 한다. 명령을 저장소 폴더에서 실행했는지 본다 |
| `Cannot connect to the Docker daemon` | Docker Desktop 이 꺼져 있다 |
| `port is already allocated`(5432·8081·8082) | 다른 프로그램(직접 설치한 PostgreSQL 등)이 그 포트를 쓰고 있다. 그 프로그램을 끈다 |
| 컨테이너 이름 `futures-risk-ops-db` 가 이미 있다 | 예전에 다른 폴더에서 띄운 것이 남아 있다. 그 폴더에서 `docker compose down` 을 한다. `-v` 를 붙이면 데이터가 지워지니 필요 없을 때만 붙인다 |
| collector 가 `Exited`, 로그에 `environment variable KIS_APP_KEY is required` 류 | 실제 시세 설정인데 키가 없다. 6번의 `.env` 를 확인하거나 2번의 가짜 시세 값으로 되돌린다 |
| `/api/risk/basis` 가 404 | 아직 체결이 없다. 장 시간인지, `docker compose --profile app logs collector` 에 오류가 있는지 본다 |
| 첫 빌드가 오래 걸린다 | 세 앱을 차례로 빌드한다. 두 번째부터는 캐시를 쓴다(만든 사람 PC 에서 캐시가 있을 때 전체가 약 1분) |

그래도 안 되면 GitHub 이슈에 증상과 로그를 적는다. **`.env` 내용, 키, 실제 시세는 붙이지 않는다.** 보안 문제는 [SECURITY.md](../SECURITY.md).

## 9. 더 하려면 (선택, 어려움)

위까지가 기본 사용이다. 아래는 만든 사람이 자기 환경에서 쓰는 구성이라, 도구 설치와 설정이 더 필요하다.

- 로컬 쿠버네티스(k3d)에 띄우기, 알람을 Slack 으로 받기: [deploy-k3d.md](deploy-k3d.md), [runbooks](runbooks/README.md)
- AI 가 알람을 조사하고, 사람이 승인하면 조치하기: [ops-agent/README.md](../ops-agent/README.md). 예약 작업은 Windows 용이고 Claude 구독이 필요하다
- 개발하기(시험 돌리기, JDK 17): [dev-setup.md](dev-setup.md)
