#!/usr/bin/env bash
# .github/release/ 스크립트 시험. 임시 git 저장소와 합성 값 파일을 쓴다. 네트워크·Docker 를 쓰지 않는다.
#
#   bash .github/release/test-release-scripts.sh
set -euo pipefail

cd "$(dirname "$0")"
HERE="$(pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

# ---- changed-apps.sh: 합성 저장소에서 커밋 범위별로 고르는 앱
repo="$tmp/repo"
mkdir -p "$repo"
git -C "$repo" init -q
git -C "$repo" config user.email synthetic@example.invalid
git -C "$repo" config user.name synthetic
git -C "$repo" config core.autocrlf false
commit() {   # commit <파일...> : 파일을 만들거나 바꾸고 커밋, SHA 출력
    for f in "$@"; do mkdir -p "$repo/$(dirname "$f")"; echo "$RANDOM" >> "$repo/$f"; done
    git -C "$repo" add -A >/dev/null
    git -C "$repo" commit -qm synthetic
    git -C "$repo" rev-parse HEAD
}
apps() { (cd "$repo" && bash "$HERE/changed-apps.sh" "$1" "$2"); }
expect_apps() {   # expect_apps <이름> <기대 JSON> <before> <after>
    local got
    got="$(apps "$3" "$4")"
    [ "$got" = "$2" ] || fail "changed-apps: $1: got $got, want $2"
    echo "ok: changed-apps $1 -> $2"
}

base="$(commit README.md)"
c_docs="$(commit docs/a.md)";                         expect_apps "docs only"           '[]'                    "$base" "$c_docs"
c_col="$(commit collector/src/A.java)";               expect_apps "collector"           '["collector"]'         "$c_docs" "$c_col"
c_db="$(commit db/src/main/resources/V9__x.sql)";     expect_apps "db -> collector"     '["collector"]'         "$c_col" "$c_db"
c_cal="$(commit config/session-calendar.yaml)";       expect_apps "calendar -> collector" '["collector"]'       "$c_db" "$c_cal"
c_risk="$(commit risk/src/B.java)";                   expect_apps "risk"                '["risk"]'              "$c_cal" "$c_risk"
c_build="$(commit settings.gradle)";                  expect_apps "build -> both"       '["collector","risk"]'  "$c_risk" "$c_build"
c_gitops="$(commit deploy/gitops/values/risk.yaml)";  expect_apps "tag values only"     '[]'                    "$c_build" "$c_gitops"
c_wf="$(commit .github/workflows/release.yml)";       expect_apps "workflow only"       '[]'                    "$c_gitops" "$c_wf"
expect_apps "range of several commits" '["collector","risk"]' "$base" "$c_risk"
expect_apps "no before (dispatch)"     '["collector","risk"]' ""      "$c_wf"
expect_apps "zero before (new branch)" '["collector","risk"]' 0000000000000000000000000000000000000000 "$c_wf"
expect_apps "unknown before"           '["collector","risk"]' 1111111111111111111111111111111111111111 "$c_wf"

# ---- set-image-tag.sh: 태그 한 줄만 바꾼다
vals="$tmp/values"
mkdir -p "$vals"
for app in collector risk; do
    cat > "$vals/$app.yaml" <<EOF
# synthetic
image:
  repository: ghcr.io/cloakingghost/futures-risk-ops-$app
  tag: "0000000000000000000000000000000000000000"
  pullPolicy: IfNotPresent
EOF
done
cp "$vals/risk.yaml" "$tmp/risk.before"
SHA=0123456789abcdef0123456789abcdef01234567
bash "$HERE/set-image-tag.sh" collector "$SHA" "$vals" >/dev/null
grep -qx "  tag: \"$SHA\"" "$vals/collector.yaml" || fail "set-image-tag: tag not set"
[ "$(diff "$tmp/risk.before" "$vals/risk.yaml" | wc -l)" = 0 ] || fail "set-image-tag: changed another app's file"
[ "$(grep -c . "$vals/collector.yaml")" = 5 ] || fail "set-image-tag: line count changed"
echo "ok: set-image-tag sets only the tag line"
bash "$HERE/set-image-tag.sh" collector "${SHA/0123/4567}" "$vals" >/dev/null || fail "set-image-tag: second update failed"
echo "ok: set-image-tag updates an existing SHA"

reject() {   # reject <이름> <인자...>
    local name="$1"; shift
    if bash "$HERE/set-image-tag.sh" "$@" >/dev/null 2>&1; then fail "set-image-tag accepted $name"; fi
    echo "ok: set-image-tag rejects $name"
}
reject "latest"        collector latest "$vals"
reject "a short SHA"   collector 0123456 "$vals"
reject "an upper SHA"  collector 0123456789ABCDEF0123456789ABCDEF01234567 "$vals"
reject "an unknown app" simulator "$SHA" "$vals"
printf 'image:\n  tag: "%s"\n  tag: "%s"\n' "$SHA" "$SHA" > "$vals/risk.yaml"
reject "two tag lines" risk "$SHA" "$vals"

echo "OK: release scripts tests passed"
