#!/usr/bin/env bash
# GitOps 값 파일 검사(U3 PR-B). CI 의 charts 잡이 부른다. 클러스터·네트워크를 쓰지 않는다.
#
#   ./deploy/gitops/check.sh
#   ./deploy/gitops/check.sh --released    # 0 태그(아직 올린 이미지 없음)도 실패로 본다(PR-C 에서 클러스터에 붙이기 전에)
#
# 시험용 환경변수: GITOPS_VALUES(값 파일 폴더. deploy/gitops/test-check.sh 가 일부러 틀린 파일로 실패하는지 본다)
#
# 확인하는 것:
#   values/collector.yaml, values/risk.yaml 에 image 키만 있다(태그 PR 이 바꾸는 범위를 좁힌다)
#   repository 는 ghcr.io/cloakingghost/futures-risk-ops-<앱>, tag 는 커밋 SHA 40자(latest·짧은 SHA 아님), pullPolicy IfNotPresent
#   차트에 값 파일을 더해 렌더링하면 이미지 줄과 pullPolicy 가 그대로 나온다
set -euo pipefail

cd "$(dirname "$0")/../.."
VALUES="${GITOPS_VALUES:-deploy/gitops/values}"
CALENDAR=config/session-calendar.yaml
released=0
[ "${1:-}" = "--released" ] && released=1

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

command -v helm >/dev/null 2>&1 || fail "'helm' is not in PATH"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

for app in collector risk; do
    f="$VALUES/$app.yaml"
    [ -f "$f" ] || fail "$f not found"
    body="$(grep -vE '^[[:space:]]*(#|$)' "$f")"
    expected_keys=$'image:\n  repository:\n  tag:\n  pullPolicy:'
    [ "$(echo "$body" | sed -E 's/^( *[a-zA-Z]+:).*/\1/')" = "$expected_keys" ] \
        || fail "$f must contain only image.repository, image.tag, image.pullPolicy (in that order)"
    repo="ghcr.io/cloakingghost/futures-risk-ops-$app"
    grep -qx "  repository: $repo" "$f" || fail "$f: repository is not $repo"
    tag="$(sed -nE 's/^  tag: "([0-9a-f]{40})"$/\1/p' "$f")"
    [ -n "$tag" ] || fail "$f: tag must be a quoted 40-char commit SHA (no 'latest', no short SHA)"
    if [ "$tag" = 0000000000000000000000000000000000000000 ]; then
        [ "$released" = 0 ] || fail "$f: no image has been released yet (tag is all zeros)"
        echo "note: $app has no released image yet (tag is all zeros)"
    fi
    grep -qx '  pullPolicy: IfNotPresent' "$f" || fail "$f: pullPolicy is not IfNotPresent"

    extra=()
    [ "$app" = collector ] && extra=(--set-file "sessionCalendar=$CALENDAR")
    helm template "$app" "deploy/helm/$app" "${extra[@]}" -f "$f" --show-only templates/deployment.yaml > "$tmp/$app.yaml"
    grep -qF "image: \"$repo:$tag\"" "$tmp/$app.yaml" || fail "$app: rendered image is not $repo:$tag"
    grep -qx '          imagePullPolicy: IfNotPresent' "$tmp/$app.yaml" || fail "$app: rendered imagePullPolicy is not IfNotPresent"
    echo "OK: $f"
done

echo "OK: gitops values checks passed"
