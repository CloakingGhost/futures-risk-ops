# deploy/argocd 스크립트가 함께 쓰는 도우미(source 로 읽는다). Application 파일을 읽어 helm template 인자를 만든다.
# 파일 형식은 deploy/argocd/check.sh 가 고정하므로 줄 단위로 읽는다(yq 없이).

# app_field <파일> <키> : 'spec.source.path' 등 한 줄 값. 키는 path·releaseName·namespace·targetRevision
app_field() {
    case "$2" in
        path) sed -nE 's/^    path: (.+)$/\1/p' "$1" ;;
        releaseName) sed -nE 's/^      releaseName: (.+)$/\1/p' "$1" ;;
        namespace) sed -nE 's/^    namespace: (.+)$/\1/p' "$1" ;;
        targetRevision) sed -nE 's/^    targetRevision: (.+)$/\1/p' "$1" ;;
        *) echo "app_field: unknown key $2" >&2; return 1 ;;
    esac
}

# app_value_files <파일> : valueFiles 항목(차트 폴더 기준 상대 경로), 한 줄에 하나
app_value_files() {
    awk '/^      valueFiles:$/ {on=1; next} on && /^        - / {sub(/^        - /, ""); print; next} {on=0}' "$1"
}

# app_file_params <파일> : fileParameters 를 'name=path' 로, 한 줄에 하나
app_file_params() {
    awk '/^      fileParameters:$/ {on=1; next}
         on && /^        - name: / {sub(/^        - name: /, ""); n=$0; next}
         on && /^          path: / {sub(/^          path: /, ""); print n "=" $0; next}
         {on=0}' "$1"
}

# app_helm_args <저장소 루트> <파일> : helm template 에 넘길 인자(줄마다 하나). Argo CD 와 같은 값으로 렌더링한다
app_helm_args() {
    local root="$1" f="$2" chart vf p
    chart="$(app_field "$f" path)"
    echo "$(app_field "$f" releaseName)"
    echo "$root/$chart"
    echo "--namespace"
    echo "$(app_field "$f" namespace)"
    # 클러스터에는 kube-prometheus-stack 의 CRD 가 있다. Argo CD 도 대상 클러스터의 API 목록을 helm 에 넘긴다(가정, S8 diff 로 확인)
    echo "--api-versions"
    echo "monitoring.coreos.com/v1"
    while IFS= read -r vf; do
        [ -n "$vf" ] || continue
        echo "-f"
        echo "$root/$chart/$vf"
    done < <(app_value_files "$f")
    while IFS= read -r p; do
        [ -n "$p" ] || continue
        echo "--set-file"
        echo "${p%%=*}=$root/$chart/${p#*=}"
    done < <(app_file_params "$f")
}
