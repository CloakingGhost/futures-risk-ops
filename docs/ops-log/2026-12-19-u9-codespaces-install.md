# 2026-12-19 (토) U9 설치 시험: Codespaces 2코어

사용자가 새 Codespace 에서 README 와 [install-test.md](../install-test.md) 를 따라 했다. 아래 '기록'은 사용자가 적은 것을 그대로 옮긴 것이고, 답변 글과 합성값 표시만 더했다. 출력의 가격은 모두 시뮬레이터가 만든 합성값이다(절대 규칙 3).

## 요약

| 항목 | 결과 |
|---|---|
| 1단계(`./gradlew test`, compose, risk API) | 성공. 13:10~13:48(38분). **Dockerfile 을 고친 뒤에** 성공했다 |
| 2단계(k3d, Helm) | 6번까지 성공. 13:48~13:55(7분). risk 상태 `UP` |
| 기계 | 2코어로 충분했다 |
| 코어시간 | Billing 화면 값은 적지 않았다. 45분 × 2코어 = 약 1.5 코어시간(계산값) |

**막힌 곳**: `docker compose up --build` 가 첫 빌드에서 실패했다. 세 이미지(collector, risk, simulator)가 동시에 빌드되면서 같은 Gradle 캐시(`/root/.gradle`)의 잠금 파일을 두고 다퉜다. 세 Dockerfile 의 캐시 마운트에 `sharing=locked`(한 번에 한 빌드만 쓴다)를 넣어 풀었다.

- 개발 PC 에서는 캐시가 이미 있어 나타나지 않았고, CI 는 이미지를 앱마다 다른 실행기에서 빌드해 걸리지 않았다.
- 처음 시험 때는 고친 판으로 새 Codespace 에서 처음부터 다시 해 보지 않았다. 같은 날 다시 시험해 성공했다(아래 '재시험').
- 대신 빌드 세 개가 차례를 기다리므로 첫 빌드는 더 오래 걸릴 수 있다(얼마나인지 재지 않았다).

**재지 않은 것**: 단계별 시각(전체만 있다), 오류 원문, 클러스터의 `/api/risk/basis` 응답.

## 재시험 (2026-12-19, 고친 판)

사용자가 알려 준 결과다: 병합 뒤 `main`(ae23d42, Dockerfile 수정 포함)에서 Codespaces 시험 **성공, 약 10분, 막힌 곳 없음**. 시각·기계 크기·단계별 시간·2단계 포함 여부는 적지 않았다.

## 기록

- 날짜: 2026-12-19 13:10
- 환경: Codespaces · 기계 크기: 2 core
- 저장소 커밋: docs/u9-docs c70046f036b66c7b84ba771469bd5fdc8c24fb34
- `check-env` 결과(WARN·FAIL·MISSING 줄만): All OK

### 1단계 — README '빠른 시작'만 본다

| 순서 | 한 일 | 시작 | 끝 | 결과(성공/실패) | 막힌 곳·오류 첫 줄 |
|---|---|---|---|---|---|
| 0 | Codespace 만들기(Code → Codespaces → Create) |ok |ok |success |None |
| 1 | `./gradlew test` (건너뛴 시험 수도 적는다) |ok |ok |success |None |
| 2 | `.env` 만들기 |ok |ok |success |None |
| 3 | `docker compose --profile app --profile sim up -d --build --wait` |ok |ok |success |RUN --mount=type=cache에 sharing=locked 옵션을 추가하면, 같은 캐시를 공유하면서도 동시에 실행되지 않고 순서대로 안전하게 접근하도록 Codespaces, local 코드 수정 함. 둘 다 커밋 및 푸시 안함 |
| 4 | `curl .../basis`, `.../simulate` | | |`{"symbol":"A01703","source":"SIMULATOR","tradedAt":"2026-12-19T04:45:16Z","tradeDate":"2026-12-19","session":"DAY","futuresPrice":405.3000,"marketBasis":0.2800,"impliedIndex":405.0200,"theoreticalPrice":405.2200,"disparityRate":0.0200},{"price":405.4000,"priceSource":"LATEST_TRADE","symbol":"A01703","priceAt":"2026-12-19T04:46:29Z","initialRate":21.75,"maintenanceRate":14.5,"result":{"pnl":1350000,"initialMargin":22043625,"maintenanceMargin":14695750,"equity":31350000,"marginCall":false,"callAmount":0,"marginCallPrice":327.49,"pointsToMarginCall":77.9100}}`,success (합성값: `source=SIMULATOR`) | |
| 5 | 끄기 |ok |ok |success |None |

- 1단계 총 시간: 2026-12-19 13:10~13:48(총38분)
- README 에서 고칠 문장: 없음 Dockerfile 수정했음
- 에러 발생 
	```bash
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ ./gradlew test

	Welcome to Gradle 8.14.3!

	Here are the highlights of this release:
	- Java 24 support
	- GraalVM Native Image toolchain selection
	- Enhancements to test reporting
	- Build Authoring improvements

	For more details see https://docs.gradle.org/8.14.3/release-notes.html

	Starting a Gradle Daemon (subsequent builds will be faster)
	OpenJDK 64-Bit Server VM warning: Sharing is only supported for boot loader classes because bootstrap classpath has been appended
	2026-12-19T04:14:07.306Z  INFO 8048 --- [ionShutdownHook] com.zaxxer.hikari.HikariDataSource       : HikariPool-1 - Shutdown initiated...
	2026-12-19T04:14:07.316Z  INFO 8048 --- [ionShutdownHook] com.zaxxer.hikari.HikariDataSource       : HikariPool-1 - Shutdown completed.

	[Incubating] Problems report is available at: file:///workspaces/futures-risk-ops/build/reports/problems/problems-report.html

	Deprecated Gradle features were used in this build, making it incompatible with Gradle 9.0.

	You can use '--warning-mode all' to show the individual deprecation warnings and determine if they come from your own scripts or plugins.

	For more on this, please refer to https://docs.gradle.org/8.14.3/userguide/command_line_interface.html#sec:command_line_warnings in the Gradle documentation.

	BUILD SUCCESSFUL in 3m 34s
	21 actionable tasks: 21 executed
	```

> 질문(사용자): 테스트 코드가 통과 된거니?
>
> 답: 통과했다. Gradle 은 시험이 하나라도 실패하면 `BUILD FAILED` 로 끝난다. `HikariPool-1 - Shutdown` 줄과 `Deprecated Gradle features` 안내는 오류가 아니다. Hikari(DB 연결 관리) 줄이 있으므로 Docker 가 필요한 DB 시험도 돌았다. 시험 수는 이 출력에 없다(개발 PC 에서는 352개).

### 2단계 — k3d + Helm, 되는 데까지

1단계 컨테이너를 내린 뒤(`docker compose --profile app --profile sim down`) 차례로 한다.

```bash
bash .devcontainer/install-k8s-tools.sh
./scripts/check-env.sh --stage 2
./deploy/k3d/up.sh                       # 클러스터
./deploy/helm/check.sh                   # 차트 검사
kubectl --context k3d-margin-watch create namespace margin-watch
# postgres 비밀번호는 무작위로 만들어 바로 Secret 에 넣는다(화면·파일에 남기지 않는다)
printf 'POSTGRES_USER=margin\nPOSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 16)" \
  | kubectl --context k3d-margin-watch -n margin-watch create secret generic postgres-credentials --from-env-file=/dev/stdin
helm install postgres deploy/helm/postgres --kube-context k3d-margin-watch -n margin-watch --wait
# GHCR 의 공개 이미지(amd64)를 쓴다. 빌드하지 않는다
helm install risk deploy/helm/risk -f deploy/gitops/values/risk.yaml --set source=SIMULATOR \
  --kube-context k3d-margin-watch -n margin-watch --wait
kubectl --context k3d-margin-watch -n margin-watch port-forward svc/risk 8082:8082
# 다른 터미널: curl http://127.0.0.1:8082/actuator/health
./deploy/k3d/down.sh                     # 끝나면 지운다
```

예상(**아직 돌려 보지 않았다**): risk 상태는 `UP`, `/api/risk/basis` 는 실패한다. 표(스키마)는 collector 가 시작할 때 만드는데, 클러스터의 collector 는 KIS 키가 있어야 해서 띄우지 않기 때문이다.

| 순서 | 한 일 | 시작 | 끝 | 결과 | 막힌 곳·오류 첫 줄 |
|---|---|---|---|---|---|
| 1 | 도구 설치와 점검 |ok |ok |success |None |
| 2 | 클러스터 만들기 |ok |ok |success |None |
| 3 | 차트 검사 |ok |ok |success |None |
| 4 | postgres 설치 |ok |ok |success |None |
| 5 | risk 설치와 상태 확인 |ok |ok |`{"status":"UP","groups":["liveness","readiness"]}`, success |None |
| 6 | 지우기 |ok |ok |success |None |

- 2단계 총 시간: 2026-12-19 13:48~13:55(총7분)
- 어디까지 됐나: 6번까지 완료
- 사용한 코어시간(Settings → Billing 에서): 아래 명령어 전문
	```bash
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ .devcontainer/install-k8s-tools.sh
	installed: kubectl v1.32.5, helm v4.3.2, k3d v5.9.0
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ ./scripts/check-env.sh --stage 2
	STATUS   TOOL            VERSION      NOTE
	OK       javac           17.0.21.1    
	OK       git             2.56.1       
	OK       docker          29.10.2      
	OK       docker-daemon   29.10.2      
	OK       docker-compose  2.40.3       
	OK       openssl         3.0.22       
	OK       curl            7.88.1       
	OK       kubectl         1.32.5       
	OK       helm            4.3.2        
	OK       k3d             5.9.0        
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ ./deploy/k3d/up.sh  
	creating cluster 'margin-watch' from /workspaces/futures-risk-ops/deploy/k3d/cluster.yaml
	INFO[0000] Using config file /workspaces/futures-risk-ops/deploy/k3d/cluster.yaml (k3d.io/v1alpha5#simple) 
	INFO[0000] Prep: Network                                
	INFO[0002] Created network 'k3d-margin-watch'           
	INFO[0002] Created image volume k3d-margin-watch-images 
	INFO[0002] Starting new tools node...                   
	INFO[0003] Creating node 'k3d-margin-watch-server-0'    
	INFO[0003] Pulling image 'ghcr.io/k3d-io/k3d-tools:5.9.0' 
	INFO[0005] Pulling image 'rancher/k3s:v1.32.5-k3s1'     
	INFO[0006] Starting node 'k3d-margin-watch-tools'       
	INFO[0015] Creating LoadBalancer 'k3d-margin-watch-serverlb' 
	INFO[0016] Pulling image 'ghcr.io/k3d-io/k3d-proxy:5.9.0' 
	INFO[0023] Using the k3d-tools node to gather environment information 
	INFO[0023] HostIP: using network gateway 172.18.0.1 address 
	INFO[0023] Starting cluster 'margin-watch'              
	INFO[0023] Starting servers...                          
	INFO[0023] Starting node 'k3d-margin-watch-server-0'    
	INFO[0031] All agents already running.                  
	INFO[0031] Starting helpers...                          
	INFO[0031] Starting node 'k3d-margin-watch-serverlb'    
	INFO[0038] Injecting records for hostAliases (incl. host.k3d.internal) and for 2 network members into CoreDNS configmap... 
	INFO[0040] Cluster 'margin-watch' created successfully! 
	INFO[0040] You can now use it like this:                
	kubectl cluster-info
	node/k3d-margin-watch-server-0 condition met
	NAME                        STATUS   ROLES                  AGE   VERSION
	k3d-margin-watch-server-0   Ready    control-plane,master   9s    v1.32.5+k3s1
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ ./deploy/helm/check.sh
	== create-secrets.sh test (fake kubectl, synthetic values)
	== case 1: profile kis: values pass through exactly, nothing else
		ok: exit 0
		ok: kis-credentials env file equals input (quotes stripped, = kept, no CR)
		ok: postgres-credentials env file equals input
		ok: no CR in the env files kubectl received
		ok: Slack key is not passed
		ok: paper keys are not passed with profile kis
		ok: no value in stdout/stderr/kubectl args
		ok: no temp files left
		ok: context is fixed to k3d-margin-watch on every call
		ok: default namespace is margin-watch
		ok: namespace is created idempotently (dry-run | apply)
		ok: secrets are piped to apply -f -
		ok: values are not put on kubectl args (only --from-env-file path)
	== case 2: profile kis-paper and custom namespace
		ok: exit 0
		ok: kis-credentials holds only the KIS_PAPER_* keys
		ok: namespace argument is used
		ok: no value in output
		ok: no temp files left
	== case 3: empty value fails by name, without printing values
		ok: exit is not 0
		ok: stderr names POSTGRES_PASSWORD
		ok: stderr does not blame keys that are fine
		ok: no value in output
		ok: kubectl was not called
		ok: no temp files left
	== case 4: missing key fails by name (profile kis-paper without KIS_PAPER_APP_KEY)
		ok: exit is not 0
		ok: stderr names KIS_PAPER_APP_KEY
		ok: no value in output
		ok: kubectl was not called
		ok: no temp files left
	== case 5: kubectl fails midway: temp files are still removed
		ok: exit is not 0
		ok: no value in output
		ok: no temp files left
	== case 6: existing postgres-credentials is not overwritten without --force
		ok: exit is not 0
		ok: stderr says postgres-credentials and --force
		ok: nothing was created or applied
		ok: no value in output
		ok: no temp files left
	== case 7: existing postgres-credentials is overwritten with --force
		ok: exit 0
		ok: postgres-credentials was created
		ok: a warning is printed
		ok: no value in output
	== case 8: --dry-run prints names only and does not touch the cluster
		ok: exit 0
		ok: prints kis-credentials
		ok: prints postgres-credentials
		ok: prints key names
		ok: prints no digits (no value lengths)
		ok: no value in output
		ok: kubectl was not called
		ok: no temp files left
	== case 9: --dry-run still fails on a missing key
		ok: exit is not 0
		ok: stderr names POSTGRES_PASSWORD
	== case 10: bad arguments fail with usage (exit 2)
		ok: '--bogus' -> exit 2
		ok: '--bogus' -> usage on stderr
		ok: '--profile nope' -> exit 2
		ok: '--profile nope' -> usage on stderr
		ok: '--namespace Bad_NS' -> exit 2
		ok: '--namespace Bad_NS' -> usage on stderr
		ok: '--env-file' -> exit 2
		ok: '--env-file' -> usage on stderr
		ok: '--profile' -> exit 2
		ok: '--profile' -> usage on stderr
		ok: 'positional' -> exit 2
		ok: 'positional' -> usage on stderr
		ok: kubectl was not called
	== case 11: missing env file fails (exit 1)
		ok: exit 1
		ok: stderr says env file not found
		ok: kubectl was not called

	all checks passed
	== backup scripts test (fake kubectl, helm, pg_dump; synthetic values)
	== case 1: backup: a new dump is kept and only the oldest ones beyond 7 are removed
		ok: exit 0
		ok: 7 backups remain
		ok: the oldest is gone
		ok: the second oldest stays
		ok: other files are untouched
	ls: cannot access '/tmp/tmp.ab2xTQCqsH/c1/pvc/.part-*': No such file or directory
		ok: no partial file is left
		ok: the password is not printed
	== case 2: backup: FAKE_DUMP_FAIL -> fails, deletes nothing
		ok: exit is not 0
		ok: all 9 old backups remain and no new one appears
	ls: cannot access '/tmp/tmp.ab2xTQCqsH/c2/pvc/.part-*': No such file or directory
		ok: no partial file is left
		ok: the account name is not printed
	== case 3: backup: FAKE_LIST_FAIL -> fails, deletes nothing
		ok: exit is not 0
		ok: all 9 old backups remain and no new one appears
	ls: cannot access '/tmp/tmp.ab2xTQCqsH/c3/pvc/.part-*': No such file or directory
		ok: no partial file is left
		ok: the account name is not printed
	== case 4: backup: FAKE_MISSING_TABLE -> fails, deletes nothing
		ok: exit is not 0
		ok: all 9 old backups remain and no new one appears
	ls: cannot access '/tmp/tmp.ab2xTQCqsH/c4/pvc/.part-*': No such file or directory
		ok: no partial file is left
		ok: the account name is not printed
	== case 5: backup: bad BACKUP_KEEP is refused (0 would delete everything)
		ok: 0 is refused
		ok: x is refused
		ok: nothing deleted
	== case 6: backup: a second run in the same second does not overwrite
		ok: first run ok
		ok: either refused or a new name
	== case 7: pull: copies only new files, checksums match, cluster files stay
		ok: exit 0
		ok: 4 on the PC
		ok: 4 in the cluster
		ok: 3 copied
		ok: contents are equal
		ok: PVC is mounted read-only
		ok: the temporary pod is deleted
		ok: never uses a tty
		ok: runs again without copying
	== case 8: pull: more than 30 on the PC -> the oldest own-format ones go, others stay
		ok: exit 0
		ok: 30 remain
		ok: oldest removed
		ok: other names stay
	== case 9: pull: Docker is off -> fails and deletes nothing
		ok: exit 1
		ok: all 40 stay
	== case 10: pull: corrupted copy -> fails, nothing kept, nothing deleted
		ok: exit 1
		ok: 31 stay, no new one
	ls: cannot access '/tmp/tmp.ab2xTQCqsH/c10/pc/.part-*': No such file or directory
		ok: no partial file
	== case 11: pull: the same name with other content -> fails, not overwritten
		ok: exit 1
		ok: PC copy unchanged
	== case 12: pull: low disk space, empty cluster, git folder, bad options -> refused
		ok: 19GB free is refused
		ok: nothing copied
		ok: empty cluster is a failure
		ok: a folder inside the repository is refused
		ok: and says why
		ok: --keep 0 is refused
		ok: --dest is required
	== case 13: pull: copies, but the newest backup is older than the last 06:30 -> exit 3
		ok: exit 3
		ok: still copied
	== case 14: pull: --log writes to the file
		ok: exit 0
		ok: log has the result
	== case 15: restore: 5 tables match -> 0, time is printed, namespace is gone
		ok: exit 0
		ok: 5 OK lines
		ok: time is printed
		ok: the PC file is what was restored
		ok: namespace removed
		ok: counts are read-only
		ok: no write goes to margin-watch
		ok: waits for the real server over TCP
		ok: existing postgres chart is reused in restore-check
		ok: a random password was made
		ok: it is not printed
		ok: it is not an argument
	== case 16: restore: one missing row -> fails, namespace is still removed
		ok: exit 1
		ok: the table is named
		ok: namespace removed
	== case 17: restore: pg_restore fails -> fails, namespace is removed
		ok: exit 1
		ok: namespace removed
	== case 18: restore: the source changes meanwhile -> cannot compare
		ok: exit 1
		ok: says why
	== case 19: restore: any other namespace is refused before touching the cluster
		ok: 'margin-watch' is refused
		ok: 'default' is refused
		ok: 'restore-check2' is refused
		ok: '' is refused
		ok: kubectl was not called
	== case 20: restore: an existing restore-check is left alone
		ok: exit 1
		ok: still there
		ok: not deleted
	== case 21: restore: the namespace cannot be deleted -> reported as a failure
		ok: exit 1
		ok: says so
	== case 22: restore: missing dump or cluster down -> fails
		ok: missing dump
		ok: cluster down

	OK: backup script tests passed (22 cases)
	== helm lint
	==> Linting collector
	[INFO] Chart.yaml: icon is recommended

	1 chart(s) linted, 0 chart(s) failed
	==> Linting risk
	[INFO] Chart.yaml: icon is recommended

	1 chart(s) linted, 0 chart(s) failed
	==> Linting postgres
	[INFO] Chart.yaml: icon is recommended

	1 chart(s) linted, 0 chart(s) failed
	==> Linting pg-backup
	[INFO] Chart.yaml: icon is recommended

	1 chart(s) linted, 0 chart(s) failed
	== helm template
	== collector: one at a time
	== collector: probes, resources, env
	== risk: probes, resources
	== postgres: one at a time, storage, service
	== postgres: probes, resources, env
	== pg-backup: schedule, missed runs, storage, script
	== ops-agent-rbac: read-only, no secrets, no cluster-wide rights
	==> Linting ops-agent-rbac
	[INFO] Chart.yaml: icon is recommended

	1 chart(s) linted, 0 chart(s) failed
	== ops-agent-rbac: operator (U5 write account) has exactly two fixed rules
	== secrets are only referenced, never written (absolute rule 2)
	OK: helm lint and template checks passed
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ kubectl --context k3d-margin-watch create namespace margin-watch
	namespace/margin-watch created
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ printf 'POSTGRES_USER=margin\nPOSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 16)" \
		| kubectl --context k3d-margin-watch -n margin-watch create secret generic postgres-credentials --from-env-file=/dev/stdin
	secret/postgres-credentials created
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ helm install postgres deploy/helm/postgres --kube-context k3d-margin-watch -n margin-watch --wait
	NAME: postgres
	LAST DEPLOYED: Sat Dec 19 04:51:46 2026
	NAMESPACE: margin-watch
	STATUS: deployed
	REVISION: 1
	DESCRIPTION: Install complete
	TEST SUITE: None
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ helm install risk deploy/helm/risk -f deploy/gitops/values/risk.yaml --set source=SIMULATOR \
		--kube-context k3d-margin-watch -n margin-watch --wait
	NAME: risk
	LAST DEPLOYED: Sat Dec 19 04:52:38 2026
	NAMESPACE: margin-watch
	STATUS: deployed
	REVISION: 1
	DESCRIPTION: Install complete
	TEST SUITE: None
	@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ kubectl --context k3d-margin-watch -n margin-watch port-forward svc/risk 8082:8082
	Forwarding from 127.0.0.1:8082 -> 8082
	Forwarding from [::1]:8082 -> 8082
	Handling connection for 8082
	^C@CloakingGhost ➜ /workspaces/futures-risk-ops (docs/u9-docs) $ ./deploy/k3d/down.sh
	INFO[0000] Deleting cluster 'margin-watch'              
	INFO[0002] Deleting cluster network 'k3d-margin-watch'  
	INFO[0002] Deleting 1 attached volumes...               
	INFO[0002] Removing cluster details from default kubeconfig... 
	INFO[0002] Removing standalone kubeconfig file (if there is one)... 
	INFO[0002] Successfully deleted cluster margin-watch!   
	```
