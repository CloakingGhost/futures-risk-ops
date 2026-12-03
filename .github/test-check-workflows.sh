#!/usr/bin/env bash
# .github/check-workflows.sh 시험. 합성 워크플로 파일로 통과해야 할 것은 통과하고 어긋난 것은 실패하는지 본다.
# 네트워크·Docker 를 쓰지 않는다. 파일 안의 SHA·다이제스트는 합성값이다.
#
#   bash .github/test-check-workflows.sh
set -euo pipefail

cd "$(dirname "$0")"
CHECK="$(pwd)/check-workflows.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

SHA=0123456789abcdef0123456789abcdef01234567
DIGEST=sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef

good() {
    cat <<EOF
name: synthetic
on: [pull_request]
permissions:
  contents: read
env:
  TOOL_IMAGE: example.invalid/tool:1.0@$DIGEST
jobs:
  a:
    runs-on: ubuntu-24.04
    steps:
      # uses: actions/checkout@v7 (주석은 보지 않는다)
      - uses: actions/checkout@$SHA # v7.0.1
      - uses: ./local-action
      - run: echo "\${{ secrets.GITHUB_TOKEN }}"
EOF
}

run_check() {   # run_check <폴더> [trivyignore]
    WORKFLOWS_DIR="$1" TRIVYIGNORE="${2:-$tmp/none}" bash "$CHECK" >/dev/null 2>&1
}

expect_pass() {
    local name="$1"
    if ! run_check "$tmp/$name" "${2:-}"; then
        WORKFLOWS_DIR="$tmp/$name" TRIVYIGNORE="${2:-$tmp/none}" bash "$CHECK" || true
        echo "FAIL: '$name' should pass" >&2
        exit 1
    fi
    echo "ok: $name passes"
}

expect_fail() {
    local name="$1"
    if run_check "$tmp/$name" "${2:-}"; then echo "FAIL: '$name' should fail" >&2; exit 1; fi
    echo "ok: $name is rejected"
}

case_file() {   # case_file <이름> <sed 식>  : 좋은 파일을 조금 바꾼 사례
    mkdir -p "$tmp/$1"
    good | sed -E "$2" > "$tmp/$1/w.yml"
}

mkdir -p "$tmp/good"; good > "$tmp/good/w.yml"
expect_pass good

case_file tag-ref         "s|actions/checkout@$SHA # v7.0.1|actions/checkout@v7|"
case_file short-sha       "s|@$SHA|@0123456|"
case_file no-version      "s|@$SHA # v7.0.1|@$SHA|"
case_file image-tag       "s|@$DIGEST||"
case_file other-secret    "s|secrets.GITHUB_TOKEN|secrets.KIS_APP_KEY|"
case_file no-permissions  "/^permissions:/,/contents: read/d"
case_file pr-target       "s|on: \[pull_request\]|on: [pull_request_target]|"
case_file latest-runner   "s|ubuntu-24.04|ubuntu-latest|"
for c in tag-ref short-sha no-version image-tag other-secret no-permissions pr-target latest-runner; do
    expect_fail "$c"
done

mkdir -p "$tmp/empty"
expect_fail empty

printf '# comment only\n\n' > "$tmp/ignore-ok"
printf '# reason: synthetic\nCVE-0000-00000 exp:2026-12-31\n' >> "$tmp/ignore-ok"
printf 'CVE-0000-00000\n' > "$tmp/ignore-noexp"
expect_pass good "$tmp/ignore-ok"
expect_fail good "$tmp/ignore-noexp"

echo "OK: check-workflows.sh tests passed"
