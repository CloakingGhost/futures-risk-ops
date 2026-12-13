#!/usr/bin/env bash
# Helm 차트 검사. helm lint, helm template 을 돌리고 렌더링 결과가 약속대로인지 확인한다.
# Day 11 CI 가 이 파일을 그대로 부른다. 하나라도 어긋나면 0 이 아닌 값으로 끝난다.
#
#   ./deploy/helm/check.sh
#
# 확인하는 것:
#   collector  replicas 1, strategy Recreate, HPA 없음, values 로 바꿀 수 없음(replicas 등을 넘기면 거절),
#              probe(liveness·readiness, 8081), 리소스(256Mi/512Mi), MaxRAMPercentage=75, 키·DB 계정은 secretKeyRef 만, 캘린더는 ConfigMap
#   risk       probe(8082), collector 와 같은 리소스, DB 계정은 secretKeyRef 만
#   postgres   StatefulSet replicas 1(values 로 바꿀 수 없음), serviceName·Service 이름 postgres:5432, PVC 템플릿 data, 이미지 postgres:16,
#              exec pg_isready probe, DB 계정은 secretKeyRef 만(비밀번호 값을 넘기면 거절)
#   pg-backup  CronJob 06:30 Asia/Seoul·놓친 실행 12시간·Forbid, PVC 는 차트를 내려도 남음, 계정은 secretKeyRef 만, 백업 스크립트 시험
#   ops-agent-rbac  ServiceAccount·Role·RoleBinding 만, 읽기 계정(rbac.yaml)은 get·list 만, Secret·ConfigMap·exec·portforward 없음,
#              services/proxy 는 Prometheus·Loki·Alertmanager 세 이름만, values 로 바꿀 수 없음(operator.enabled 하나만).
#              쓰기 계정(operator.yaml, U5)은 margin-watch 의 두 규칙이 줄 그대로일 때만 통과, operator.enabled=false 면 사라짐
set -euo pipefail

cd "$(dirname "$0")"
CALENDAR=../../config/session-calendar.yaml

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

command -v helm >/dev/null 2>&1 || fail "'helm' is not in PATH (see docs/ops-log/2026-11-16-k8s-tools-install.md)"
[ -f "$CALENDAR" ] || fail "$CALENDAR not found"

echo "== create-secrets.sh test (fake kubectl, synthetic values)"
bash ../k3d/test-create-secrets.sh

echo "== backup scripts test (fake kubectl, helm, pg_dump; synthetic values)"
bash ../backup/test-backup-scripts.sh

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "== helm lint"
helm lint collector --set-file sessionCalendar="$CALENDAR"
helm lint risk
helm lint postgres
helm lint pg-backup

echo "== helm template"
helm template collector collector --set-file sessionCalendar="$CALENDAR" > "$tmp/collector.yaml"
helm template risk risk > "$tmp/risk.yaml"
helm template postgres postgres > "$tmp/postgres.yaml"
helm template pg-backup pg-backup > "$tmp/pg-backup.yaml"
helm template collector collector --set-file sessionCalendar="$CALENDAR" --show-only templates/deployment.yaml > "$tmp/collector-deployment.yaml"
helm template risk risk --show-only templates/deployment.yaml > "$tmp/risk-deployment.yaml"

echo "== collector: one at a time"
grep -qx '  replicas: 1' "$tmp/collector-deployment.yaml" || fail "collector Deployment is not 'replicas: 1'"
grep -qx '    type: Recreate' "$tmp/collector-deployment.yaml" || fail "collector Deployment strategy is not Recreate"
if grep -q 'HorizontalPodAutoscaler' "$tmp/collector.yaml"; then fail "collector must not have a HorizontalPodAutoscaler"; fi
# values 로 바꿀 수 없다: 아래를 넘기면 values.schema.json 이 거절해야 한다
for opt in replicas=3 replicaCount=3 autoscaling.enabled=true strategy.type=RollingUpdate; do
    if helm template collector collector --set-file sessionCalendar="$CALENDAR" --set "$opt" >/dev/null 2>&1; then
        fail "collector accepted --set $opt (it must stay at 1 replica with Recreate)"
    fi
done
# 캘린더 없이는 설치되지 않는다
if helm template collector collector >/dev/null 2>&1; then fail "collector rendered without sessionCalendar"; fi

echo "== collector: probes, resources, env"
grep -q 'containerPort: 8081' "$tmp/collector-deployment.yaml" || fail "collector port is not 8081"
grep -q 'path: /actuator/health/liveness' "$tmp/collector-deployment.yaml" || fail "collector liveness path missing"
grep -q 'path: /actuator/health/readiness' "$tmp/collector-deployment.yaml" || fail "collector readiness path missing"
grep -q 'memory: 256Mi' "$tmp/collector-deployment.yaml" || fail "collector requests.memory is not 256Mi"
grep -q 'memory: 512Mi' "$tmp/collector-deployment.yaml" || fail "collector limits.memory is not 512Mi"
grep -q 'XX:MaxRAMPercentage=75' "$tmp/collector-deployment.yaml" || fail "collector MaxRAMPercentage=75 missing"
grep -q 'kind: ConfigMap' "$tmp/collector.yaml" || fail "collector session calendar ConfigMap missing"
grep -q 'name: collector-session-calendar' "$tmp/collector-deployment.yaml" || fail "collector does not mount the session calendar ConfigMap"

echo "== risk: probes, resources"
grep -q 'containerPort: 8082' "$tmp/risk-deployment.yaml" || fail "risk port is not 8082"
grep -q 'path: /actuator/health/liveness' "$tmp/risk-deployment.yaml" || fail "risk liveness path missing"
grep -q 'path: /actuator/health/readiness' "$tmp/risk-deployment.yaml" || fail "risk readiness path missing"
grep -q 'memory: 256Mi' "$tmp/risk-deployment.yaml" || fail "risk requests.memory is not 256Mi"
grep -q 'memory: 512Mi' "$tmp/risk-deployment.yaml" || fail "risk limits.memory is not 512Mi"
grep -q 'XX:MaxRAMPercentage=75' "$tmp/risk-deployment.yaml" || fail "risk MaxRAMPercentage=75 missing"

echo "== postgres: one at a time, storage, service"
# 렌더링 결과 전체에서 StatefulSet 몫만 따로 본다(values 로 바꿀 수 없는 값은 템플릿 쪽 줄을 확인한다)
helm template postgres postgres --show-only templates/statefulset.yaml > "$tmp/postgres-statefulset.yaml"
helm template postgres postgres --show-only templates/service.yaml > "$tmp/postgres-service.yaml"
grep -qx 'kind: StatefulSet' "$tmp/postgres-statefulset.yaml" || fail "postgres is not a StatefulSet"
grep -qx '  replicas: 1' "$tmp/postgres-statefulset.yaml" || fail "postgres StatefulSet is not 'replicas: 1'"
grep -qx '  serviceName: postgres' "$tmp/postgres-statefulset.yaml" || fail "postgres StatefulSet serviceName is not postgres"
grep -qx '  volumeClaimTemplates:' "$tmp/postgres-statefulset.yaml" || fail "postgres volumeClaimTemplates missing"
grep -qx '        name: data' "$tmp/postgres-statefulset.yaml" || fail "postgres volumeClaimTemplates is not named data"
grep -q 'storage: 10Gi' "$tmp/postgres-statefulset.yaml" || fail "postgres PVC size is not 10Gi"
grep -q 'storageClassName: local-path' "$tmp/postgres-statefulset.yaml" || fail "postgres PVC storageClassName is not local-path"
grep -q 'mountPath: /var/lib/postgresql/data$' "$tmp/postgres-statefulset.yaml" || fail "postgres data volume is not mounted at /var/lib/postgresql/data"
grep -q 'image: "postgres:16"' "$tmp/postgres-statefulset.yaml" || fail "postgres image is not postgres:16"
grep -qx '  name: postgres' "$tmp/postgres-service.yaml" || fail "postgres Service name is not postgres"
grep -qx '  clusterIP: None' "$tmp/postgres-service.yaml" || fail "postgres Service is not headless"
grep -q 'port: 5432' "$tmp/postgres-service.yaml" || fail "postgres Service port is not 5432"
# 값으로 바꿀 수 없다: 아래를 넘기면 values.schema.json 이 거절해야 한다
for opt in replicas=3 replicaCount=3 password=x user=x; do
    if helm template postgres postgres --set "$opt" >/dev/null 2>&1; then
        fail "postgres accepted --set $opt (replicas stay 1 and credentials come only from the Secret)"
    fi
done

echo "== postgres: probes, resources, env"
grep -q 'name: PGDATA' "$tmp/postgres-statefulset.yaml" || fail "postgres PGDATA missing"
grep -q 'value: /var/lib/postgresql/data/pgdata' "$tmp/postgres-statefulset.yaml" || fail "postgres PGDATA is not a subdirectory of the mount"
grep -q 'value: futures_risk_ops' "$tmp/postgres-statefulset.yaml" || fail "postgres POSTGRES_DB is not futures_risk_ops"
for probe in startupProbe livenessProbe readinessProbe; do
    grep -A3 "$probe:" "$tmp/postgres-statefulset.yaml" | grep -q 'pg_isready' || fail "postgres $probe does not run pg_isready"
done
grep -q 'memory: 256Mi' "$tmp/postgres-statefulset.yaml" || fail "postgres requests.memory is not 256Mi"
grep -q 'memory: 1Gi' "$tmp/postgres-statefulset.yaml" || fail "postgres limits.memory is not 1Gi"
grep -q 'terminationGracePeriodSeconds: 60' "$tmp/postgres-statefulset.yaml" || fail "postgres terminationGracePeriodSeconds is not 60"

echo "== pg-backup: schedule, missed runs, storage, script"
helm template pg-backup pg-backup --show-only templates/cronjob.yaml > "$tmp/pg-backup-cronjob.yaml"
helm template pg-backup pg-backup --show-only templates/pvc.yaml > "$tmp/pg-backup-pvc.yaml"
grep -qx 'kind: CronJob' "$tmp/pg-backup-cronjob.yaml" || fail "pg-backup is not a CronJob"
grep -qx '  schedule: "30 6 \* \* \*"' "$tmp/pg-backup-cronjob.yaml" || fail "pg-backup schedule is not 06:30"
grep -qx '  timeZone: "Asia/Seoul"' "$tmp/pg-backup-cronjob.yaml" || fail "pg-backup timeZone is not Asia/Seoul"
grep -qx '  startingDeadlineSeconds: 43200' "$tmp/pg-backup-cronjob.yaml" || fail "pg-backup startingDeadlineSeconds is not 12h"
grep -qx '  concurrencyPolicy: Forbid' "$tmp/pg-backup-cronjob.yaml" || fail "pg-backup concurrencyPolicy is not Forbid"
grep -q 'image: "postgres:16"' "$tmp/pg-backup-cronjob.yaml" || fail "pg-backup image is not postgres:16"
grep -A1 'name: BACKUP_KEEP' "$tmp/pg-backup-cronjob.yaml" | grep -q 'value: "7"' || fail "pg-backup does not keep 7"
grep -q 'runAsNonRoot: true' "$tmp/pg-backup-cronjob.yaml" || fail "pg-backup runs as root"
grep -qx '    helm.sh/resource-policy: keep' "$tmp/pg-backup-pvc.yaml" || fail "pg-backup PVC would be deleted on uninstall"
grep -q 'storage: 2Gi' "$tmp/pg-backup-pvc.yaml" || fail "pg-backup PVC size is not 2Gi"
grep -q 'pg_restore --list' "$tmp/pg-backup.yaml" || fail "pg-backup script is missing from the ConfigMap"
for opt in password=x user=x concurrencyPolicy=Allow keep=0 startingDeadlineSeconds=5; do
    if helm template pg-backup pg-backup --set "$opt" >/dev/null 2>&1; then fail "pg-backup accepted --set $opt"; fi
done

echo "== ops-agent-rbac: read-only, no secrets, no cluster-wide rights"
helm lint ops-agent-rbac
# 읽기 계정 검사는 rbac.yaml 만 본다. 쓰기 계정(operator.yaml)은 아래에서 따로 줄 그대로 본다
helm template ops-agent-rbac ops-agent-rbac -n margin-watch --show-only templates/rbac.yaml > "$tmp/rbac.yaml"
helm template ops-agent-rbac ops-agent-rbac -n margin-watch > "$tmp/rbac-all.yaml"
if grep -E '^kind:' "$tmp/rbac.yaml" | grep -qvxE 'kind: (ServiceAccount|Role|RoleBinding)'; then
    fail "ops-agent-rbac renders something other than ServiceAccount, Role, RoleBinding"
fi
if grep -E '^kind:' "$tmp/rbac-all.yaml" | grep -qvxE 'kind: (ServiceAccount|Role|RoleBinding)'; then
    fail "ops-agent-rbac renders something other than ServiceAccount, Role, RoleBinding"
fi
if grep -v '^ *#' "$tmp/rbac-all.yaml" | grep -q 'ClusterRole'; then fail "ops-agent-rbac must not use ClusterRole"; fi
# 규칙은 한 줄 목록 형식만 받는다. 줄 모양이 다르면(블록 목록 등) 검사를 못 하므로 실패로 본다
rules="$(grep -c '^  - apiGroups: \[' "$tmp/rbac.yaml")"
[ "$(grep -cxE '    verbs: \["get"(, "list")?\]' "$tmp/rbac.yaml")" = "$rules" ] || fail "ops-agent-rbac has a verb other than get/list"
[ "$(grep -cE 'verbs' <(grep -v '^ *#' "$tmp/rbac.yaml"))" = "$rules" ] || fail "ops-agent-rbac verbs lines do not match the rules"
[ "$(grep -cxE '    resources: \["[a-z/]+"(, "[a-z/]+")*\]' "$tmp/rbac.yaml")" = "$rules" ] || fail "ops-agent-rbac resources are not a plain list (no wildcard)"
if grep -E '^    resources:' "$tmp/rbac.yaml" | grep -qE 'secrets|configmaps|pods/exec|pods/portforward|pods/attach|serviceaccounts|nodes'; then
    fail "ops-agent-rbac grants a forbidden resource"
fi
[ "$(grep -c 'services/proxy' <(grep '^    resources:' "$tmp/rbac.yaml"))" = 1 ] || fail "services/proxy must appear in exactly one rule"
grep -A1 -xE '    resources: \["services/proxy"\]' "$tmp/rbac.yaml" \
    | grep -qxF '    resourceNames: ["kube-prometheus-stack-prometheus:9090", "loki:3100", "kube-prometheus-stack-alertmanager:9093"]' \
    || fail "services/proxy is not limited to the Prometheus, Loki and Alertmanager services"
for opt in rules=x verbs=delete serviceAccountName=default namespace=kube-system operator.verbs=delete operator.enabled=yes; do
    if helm template ops-agent-rbac ops-agent-rbac --set "$opt" >/dev/null 2>&1; then fail "ops-agent-rbac accepted --set $opt"; fi
done

echo "== ops-agent-rbac: operator (U5 write account) has exactly two fixed rules"
helm template ops-agent-rbac ops-agent-rbac -n margin-watch --show-only templates/operator.yaml > "$tmp/operator.yaml"
# 주석을 뺀 렌더링이 아래 기대 모양과 줄 그대로 같아야 한다(동사·자원·이름을 하나라도 더하면 실패)
expected_rules='rules:
  - apiGroups: ["apps"]
    resources: ["deployments"]
    resourceNames: ["risk", "collector"]
    verbs: ["get", "patch"]
  - apiGroups: ["apps"]
    resources: ["deployments/scale"]
    resourceNames: ["collector"]
    verbs: ["patch"]'
got_rules="$(awk '/^rules:/{p=1} /^---/{p=0} p' "$tmp/operator.yaml" | sed '/^ *$/d')"
[ "$got_rules" = "$expected_rules" ] || fail "operator Role rules differ from the two fixed rules"
[ "$(grep -c '^  namespace: margin-watch$' "$tmp/operator.yaml")" = 3 ] || fail "operator objects must all be in margin-watch"
grep -qx 'automountServiceAccountToken: false' "$tmp/operator.yaml" || fail "operator account must not mount a token"
[ "$(grep -c '^    resourceNames:' "$tmp/operator.yaml")" = 2 ] || fail "every operator rule must name its targets"
if helm template ops-agent-rbac ops-agent-rbac --set operator.enabled=false | grep -q 'ops-agent-operator'; then
    fail "operator.enabled=false still renders the write account"
fi
helm template ops-agent-rbac ops-agent-rbac --set operator.enabled=false | grep -q 'name: ops-agent-reader' \
    || fail "operator.enabled=false must keep the read account"

echo "== secrets are only referenced, never written (absolute rule 2)"
# 키·DB 계정 환경변수 바로 다음 줄이 'value:' 이면 값을 직접 쓴 것이다. 'valueFrom:'(secretKeyRef)여야 한다
for file in collector-deployment.yaml risk-deployment.yaml postgres.yaml pg-backup.yaml; do
    if grep -A1 -E '^ +- name: (PGUSER|PGPASSWORD|POSTGRES_USER|POSTGRES_PASSWORD|KIS_APP_KEY|KIS_APP_SECRET|KIS_PAPER_APP_KEY|KIS_PAPER_APP_SECRET)$' "$tmp/$file" | grep -qE '^ +value:'; then
        fail "$file writes a credential as a plain value (use secretKeyRef)"
    fi
done
grep -q 'secretKeyRef' "$tmp/collector-deployment.yaml" || fail "collector has no secretKeyRef"
grep -q 'secretKeyRef' "$tmp/risk-deployment.yaml" || fail "risk has no secretKeyRef"
grep -q 'secretKeyRef' "$tmp/postgres-statefulset.yaml" || fail "postgres has no secretKeyRef"
[ "$(grep -c 'secretKeyRef' "$tmp/pg-backup-cronjob.yaml")" = 2 ] || fail "pg-backup must read both DB credentials from the Secret"
# 모의투자 프로필은 모의투자 키 이름을, 실전은 실전 키 이름만 읽는다
helm template collector collector --set-file sessionCalendar="$CALENDAR" --set profile=kis-paper --show-only templates/deployment.yaml > "$tmp/paper.yaml"
grep -q 'key: KIS_PAPER_APP_KEY' "$tmp/paper.yaml" || fail "kis-paper profile does not read KIS_PAPER_APP_KEY"
if grep -qE 'key: KIS_APP_(KEY|SECRET)' "$tmp/paper.yaml"; then fail "kis-paper profile reads the real KIS_APP_* keys"; fi
if grep -qE 'key: KIS_PAPER_APP_(KEY|SECRET)' "$tmp/collector-deployment.yaml"; then fail "kis profile reads the paper keys"; fi

echo "OK: helm lint and template checks passed"
