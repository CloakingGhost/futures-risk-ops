#!/usr/bin/env bash
# 워크플로 규칙 검사(U3 PR-A). CI 의 scripts 잡이 부르고, PC 의 Git Bash 에서도 돈다. 네트워크를 쓰지 않는다.
#
#   bash .github/check-workflows.sh
#
# 확인하는 것(docs/ci.md):
#   액션      외부 액션은 커밋 SHA 40자로 고정하고 같은 줄 주석에 버전(# vX.Y.Z)을 적는다. 태그·브랜치로 부르지 않는다
#   이미지    env 의 *_IMAGE 값은 다이제스트(@sha256:64자)로 고정한다
#   비밀      secrets.* 는 GITHUB_TOKEN 만 쓴다(KIS 키·DB 계정·웹훅을 워크플로에 넣지 않는다, 절대 규칙 2)
#   권한      파일마다 맨 위 permissions: 가 있다. pull_request_target 을 쓰지 않는다(포크 PR 에 쓰기 토큰이 간다)
#   러너      runs-on 에 -latest 를 쓰지 않는다(러너 판이 말없이 바뀌지 않게)
#   예외      .trivyignore 의 예외 줄은 'ID exp:YYYY-MM-DD' 형식(만료일 필수)
# 시험용 환경변수: WORKFLOWS_DIR, TRIVYIGNORE (.github/test-check-workflows.sh 가 일부러 틀린 파일로 실패하는지 본다)
set -euo pipefail

cd "$(dirname "$0")/.."
WORKFLOWS_DIR="${WORKFLOWS_DIR:-.github/workflows}"
TRIVYIGNORE="${TRIVYIGNORE:-.trivyignore}"

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

shopt -s nullglob
files=("$WORKFLOWS_DIR"/*.yml "$WORKFLOWS_DIR"/*.yaml)
[ "${#files[@]}" -gt 0 ] || fail "no workflow files in $WORKFLOWS_DIR"

for f in "${files[@]}"; do
    # 주석 줄은 빼고 본다
    body="$(grep -vE '^[[:space:]]*#' "$f" || true)"

    while IFS= read -r line; do
        [ -n "$line" ] || continue
        ref="$(echo "$line" | sed -E 's/^[[:space:]]*-?[[:space:]]*uses:[[:space:]]*//')"
        case "$ref" in
            ./*) continue ;;   # 저장소 안의 액션
        esac
        echo "$ref" | grep -qE '^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}[[:space:]]+#[[:space:]]*v[0-9]+(\.[0-9]+)*' \
            || fail "$f: action is not pinned to a 40-char commit SHA with a '# vX.Y.Z' comment: $ref"
    done < <(echo "$body" | grep -E '^[[:space:]]*-?[[:space:]]*uses:' || true)

    while IFS= read -r line; do
        [ -n "$line" ] || continue
        echo "$line" | grep -qE '@sha256:[0-9a-f]{64}([[:space:]]|$)' || fail "$f: image is not pinned by digest: $line"
    done < <(echo "$body" | grep -E '^[[:space:]]*[A-Z0-9_]+_IMAGE:' || true)

    if echo "$body" | grep -oE 'secrets\.[A-Za-z0-9_]+' | grep -vqx 'secrets.GITHUB_TOKEN'; then
        fail "$f: uses a secret other than GITHUB_TOKEN"
    fi
    if echo "$body" | grep -qE "secrets\[" ; then fail "$f: indexes secrets dynamically"; fi
    echo "$body" | grep -qE '^permissions:' || fail "$f: no top-level 'permissions:' (default must be read-only)"
    if echo "$body" | grep -qE '(^|[^A-Za-z_])pull_request_target([^A-Za-z_]|$)'; then fail "$f: pull_request_target is not allowed"; fi
    if echo "$body" | grep -qE 'runs-on:.*-latest'; then fail "$f: runs-on must name a fixed runner image, not *-latest"; fi
    echo "OK: $f"
done

if [ -f "$TRIVYIGNORE" ]; then
    while IFS= read -r line; do
        line="${line%$'\r'}"
        [ -n "${line// /}" ] || continue
        case "$line" in \#*) continue ;; esac
        echo "$line" | grep -qE '^[A-Za-z0-9._:-]+ exp:[0-9]{4}-[0-9]{2}-[0-9]{2}$' \
            || fail "$TRIVYIGNORE: exception must be 'ID exp:YYYY-MM-DD': $line"
    done < "$TRIVYIGNORE"
    echo "OK: $TRIVYIGNORE"
fi

echo "OK: workflow rules passed"
