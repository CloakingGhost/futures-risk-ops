# v0.1 출시 확인 목록

2026-12-19 작성(U9). v0.1 태그(특정 커밋에 붙이는 버전 이름표)를 달기 **전에** 모두 확인한다. 하나라도 아니면 태그를 달지 않고 이유를 적는다. 칸은 태그를 다는 사람이 확인한 날짜와 함께 체크한다.

## 1. 시험과 CI

- [ ] 태그를 달 커밋에서 `ci` 가 녹색이다: `gh run list --branch main --limit 3`
- ~~같은 커밋에서 PC 로도 통과한다~~ → `ci` 가 같은 시험을 모두 돌리므로 PC 에서 따로 확인하지 않는다(2026-12-19 사용자 결정)
- [x] (마지막 리플레이 뒤에 `collector/`·`db/`·`replayer/` 의 코드가 바뀐 경우만) 리플레이 회귀 확인: 합성 파일을 연습 구역에서 다시 흘려 collector 가 적재한 건수가 파일 건수와 같다([deploy/replay/README.md](../deploy/replay/README.md)). 장 닫힌 때만. 2026-12-19 현재 바뀐 코드 없음. 확인 2026-12-19: 12/17 뒤 `collector/src` 는 시험 코드 1건(6f3b4ef)만 바뀌었다
- [x] `.trivyignore` 예외의 만료일이 지나지 않았다. 확인 2026-12-19: 2건, 만료 2027-01-31

## 2. 비밀값과 실제 시세 (전체 이력)

- [x] main 의 최신 `ci` 가운데 `secrets` 잡(전체 이력 gitleaks)이 녹색이다. PR 의 `secrets` 는 그 PR 의 커밋만 본다. 확인 2026-12-19: `1bc9425` 의 `secrets` 성공(태그 커밋에서 다시 본다)
- [x] 이력에 데이터 파일이 없다. 아래 결과가 합성 파일(`synthetic-small.csv`)뿐인지 본다
  ```bash
  git log --all --name-only --pretty=format: | grep -iE '\.(csv|gz|dump|sql\.gz|har|pcap|capture|tick|mst|zip)$' | sort -u
  ```
- [x] 위 목록의 파일은 첫 줄이 `# synthetic` 이거나, 코드가 만든 값임을 설명할 수 있다. 확인 2026-12-19: `synthetic-small.csv` 하나, 첫 줄 `# synthetic`
- [x] 문서·운영 기록에 실제 가격·거래량 값이 없다(시각·건수·비율만). `docs/` 를 사람이 훑는다 확인 2026-12-19: 가격 모양 숫자를 검색해 나온 것은 합성값뿐이었다([기록](ops-log/2026-12-19-v01-release-check.md))
- [x] 문서에 개인 경로·이메일·계좌번호·Slack ID 가 없다. 2026-12-19 지금 문서는 패턴 검색으로 확인해 개인 경로 4곳을 지웠다(옛 커밋 이력에는 남아 있다). 계좌번호는 사용자가 확인했다(2026-12-19, 사용자 보고)

## 3. 저장소 기본 파일

- [x] [LICENSE](../LICENSE)(Apache-2.0). 확인 2026-12-19
- [x] [README](../README.md) 의 면책 문구(투자 조언 아님, 결과 책임 없음, 주문 기능 없음). 확인 2026-12-19
- [x] [SECURITY.md](../SECURITY.md) 가 있고, GitHub 저장소의 **Private vulnerability reporting 이 켜져 있다**(Settings → Code security). 2026-12-19: 처음엔 꺼져 있었고, 같은 날 사용자가 켠 것을 확인했다(`enabled: true`)
- [x] SECURITY.md 의 답변 기간 빈칸을 채웠거나, 비워 두기로 정했다 → 처음 답변 2일, 수정 7일(2026-12-19 사용자 결정)

## 4. 빠른 시작 실제 확인

2026-12-19 개발 PC 에서 README 의 compose 명령을 따로 만든 프로젝트 이름으로 돌렸다: 54초 뒤 모든 서비스가 정상이 됐고, risk API 두 호출이 200 이었다(합성 시세). 이미지·의존성 캐시가 있는 PC 라 새 환경 확인을 대신하지 않는다.

- [x] 처음 보는 환경(Codespaces)에서 README 만 보고 1단계 성공: [install-test.md](install-test.md). 2026-12-19 첫 시험은 Dockerfile 을 고친 뒤 성공했고, 같은 날 병합된 `main`(ae23d42)에서 다시 해 약 10분에 막힘 없이 성공했다(사용자 보고, [기록](ops-log/2026-12-19-u9-codespaces-install.md)). 그 뒤 설치 절차(compose·Dockerfile·README 빠른 시작)가 바뀌면 다시 한다
- [x] 걸린 시간과 막힌 곳을 기록하고 고쳤다(README 는 고칠 문장 없음, Dockerfile 수정)
- [x] (선택) 2단계 k3d + Helm 이 되는 데까지 기록했다(6번까지 성공)

## 5. 배포 대상과 이미지 (arm64)

**2026-12-19: 해당 없음.** ARM 서버를 배정받지 않는 것으로 보고, v0.1 은 소스를 받아 자기 PC 에서 빌드해 쓰는 방식으로 낸다([local-guide.md](local-guide.md), 사용자 결정). 아래 칸은 서버가 배정되면 다시 쓴다.

배포 예정지는 OCI(Oracle Cloud)의 ARM 무료 서버다. **아직 배정받지 못했고, 못 받을 수도 있다.** 2026-12-19 에 저장소와 이미지를 확인한 결과:

- `.github/workflows/release.yml` 은 `ubuntu-24.04`(x86-64) 러너에서 `--platform` 없이 `docker build` 한다. **GHCR 이미지는 amd64(x86-64)만 있다.** ARM 서버에서는 그대로 뜨지 않는다.
- 베이스 이미지(`eclipse-temurin:17-jre`·`17-jdk`, `postgres:16`)는 `linux/arm64` 를 제공한다(`docker buildx imagetools inspect` 로 확인).

ARM 서버가 배정되면:

- [ ] release 가 arm64 이미지도 만든다. 후보: GitHub 의 arm64 러너 `ubuntu-24.04-arm`(공개 저장소는 무료, [GitHub 문서](https://docs.github.com/en/actions/reference/runners/github-hosted-runners))에서 빌드해 두 아키텍처를 한 태그로 묶는다
- [ ] arm64 이미지도 같은 기준으로 Trivy 를 통과한다(ci 의 `images` 잡 포함)
- [ ] `deploy/gitops/check.sh` 의 태그 검사가 그대로 통과한다
- [ ] 클러스터에 함께 뜨는 이미지(Prometheus 묶음, Loki, Alloy, Argo CD, Toxiproxy)가 arm64 를 제공하는지 확인한다(2026-12-19 확인하지 않음)
- [ ] 예약 작업(`register-*.ps1`: 응답기, 실행기, 백업 복사)은 Windows 전용이다. 리눅스 서버에서 대신할 방법을 정한다
- [ ] Loki 보존 72시간은 노트북 디스크(할당 60GB) 때문에 정한 값이다. 서버 디스크에 맞춰 다시 정한다. Prometheus 보존(7일, 8GB)과 디스크 알람 기준(48GB)도 같이 본다

ARM 서버를 못 받으면 이 절은 '해당 없음'으로 적고 v0.1 은 x86-64 만 지원한다고 CHANGELOG 에 남긴다.

Terraform(클라우드 자원을 코드로 만드는 도구) 모듈은 **배포 플랫폼이 정해진 뒤** 만든다. v0.1 의 조건이 아니다.

## 6. 변경 기록과 알려진 한계

- [x] [CHANGELOG.md](../CHANGELOG.md) 의 0.1.0 에 날짜를 적고, 마지막 병합까지 반영했다. 2026-12-21(이 점검 PR 에서)
- [x] 알려진 한계가 [open-items](history/open-items.md) 와 맞다. 확인 2026-12-19(휴장일 한계를 CHANGELOG 에 더했다)
- [x] 증거금률 값과 확인 날짜가 최신이다([margin-rates](history/margin-rates.md). 2026-12-19 사용자 확인, 다음 점검 2027-01-04. 태그가 그 뒤면 다시 본다)
- [x] 알람 사각지대 두 가지(시작 뒤 체결 0, collector 지표 소실)를 v0.1 전에 고쳤다(2026-12-19, 알람 ①. [open-items](history/open-items.md))
- [x] collector 0대 알람 → AI 켜기 제안 → 승인 → 켜짐을 실제 클러스터에서 한 번 확인했다. 2026-12-21 16:36~16:47: 0대로 내림 → 알람 22초 → AI 제안 17.5초 → 사람 승인 → 켜짐 확인 11.0초 → 알람 해소([ops-log](ops-log/2026-12-21-v01-release-drill.md)). 확인하지 못한 것: 야간장 개장(18:00) 뒤 KIS 구독(그때 접속하도록 닫혀 있었다)
- [x] 증거금률이 그 달 값이다(`risk/src/main/resources/application.yml`, [margin-rates](history/margin-rates.md)). 확인 2026-12-19(12월 값)

## 7. 되돌리기

- [x] 직전 배포의 이미지 태그를 적어 두었다(`deploy/gitops/values/*.yaml` 의 지금 값). 되돌리기는 그 태그로 되돌리는 PR 을 병합하는 것이다. collector 는 그 뒤 창 안에서 수동 동기화한다([deploy-argocd.md](deploy-argocd.md)). 2026-12-19 기록: collector·risk `ae23d42`(지금), 그 전 `e6ec0c8`. 2026-12-21 기록: collector `34f035c`(지금), 그 전 `ae23d42`. risk `1bc9425`(지금), 그 전 `ae23d42`
- [x] 태그를 달기 직전 백업이 PC 에 있다(`pull-backups.log`). 2026-12-21 16:51 백업 2개를 PC 로 복사하고 sha256 이 맞다(그 전 마지막은 12/19 13:29였다). 자세한 것은 [security-checklist](security-checklist.md) 6번
- [x] DB 구조(Flyway)가 바뀌었다면 옛 이미지가 새 구조에서 도는지 확인했다. 안 돌면 되돌리기는 백업 복원이다. 확인 2026-12-19: `e6ec0c8` 뒤로 `db/` 변경 없음
- [ ] 잘못 단 태그는 지우지 않고 다음 패치 버전(0.1.1)을 낸다. 비밀값이 새었으면 태그와 상관없이 **키를 먼저 폐기**한다

## 태그 다는 법

```bash
git switch main && git pull
git tag -a v0.1.0 -m "v0.1.0"
git push origin v0.1.0          # 사람이 확인하고 실행한다
gh release create v0.1.0 --title v0.1.0 --notes-file <CHANGELOG 의 0.1.0 절>
```
