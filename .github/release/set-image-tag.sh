#!/usr/bin/env bash
# release 워크플로: deploy/gitops/values/<앱>.yaml 의 image.tag 한 줄만 바꾼다(U3 PR-B). 태그 PR 이 바꾸는 것은 이 줄뿐이다.
#
#   bash .github/release/set-image-tag.sh <collector|risk> <커밋 SHA 40자> [values 폴더]
#
# 태그는 커밋 SHA 40자만 받는다(latest·짧은 SHA 거절). 파일에 tag 줄이 정확히 하나 있어야 한다.
set -euo pipefail

app="${1:?usage: set-image-tag.sh <collector|risk> <sha40> [values-dir]}"
sha="${2:?usage: set-image-tag.sh <collector|risk> <sha40> [values-dir]}"
dir="${3:-$(dirname "$0")/../../deploy/gitops/values}"
file="$dir/$app.yaml"

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

case "$app" in collector|risk) ;; *) fail "unknown app '$app' (collector or risk)" ;; esac
echo "$sha" | grep -qxE '[0-9a-f]{40}' || fail "tag must be a 40-char lowercase commit SHA, got '$sha'"
[ -f "$file" ] || fail "$file not found"
pattern='^  tag: "[0-9a-f]{40}"$'
[ "$(grep -cE "$pattern" "$file")" = 1 ] || fail "$file must have exactly one line '  tag: \"<sha40>\"'"

sed -i -E "s/^  tag: \"[0-9a-f]{40}\"$/  tag: \"$sha\"/" "$file"
grep -qx "  tag: \"$sha\"" "$file" || fail "could not set the tag in $file"
echo "$app: tag -> $sha"
