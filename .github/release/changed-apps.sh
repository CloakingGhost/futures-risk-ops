#!/usr/bin/env bash
# release 워크플로: 커밋 범위에서 이미지를 다시 만들어야 하는 앱을 고른다(U3 PR-B). 출력은 JSON 배열 한 줄.
#
#   bash .github/release/changed-apps.sh <before-sha> <after-sha>    # 예: ["collector","risk"], 없으면 []
#
# before 가 비었거나 0 이거나 저장소에 없으면(첫 푸시, 수동 실행) 모든 앱을 고른다.
# 경로 기준(jar 에 들어가는 것):
#   collector  collector/ db/(마이그레이션이 jar 에 들어간다) config/(세션 캘린더가 jar 에 들어간다)
#   risk       risk/
#   둘 다      build.gradle settings.gradle gradle/ gradlew (빌드 설정·의존성 판)
# 문서·태그 값(deploy/gitops/values/)만 바뀐 병합은 워크플로의 paths-ignore 가 먼저 거른다.
set -euo pipefail

before="${1:-}"
after="${2:?usage: changed-apps.sh <before-sha> <after-sha>}"
ALL='["collector","risk"]'

if [ -z "$before" ] || [ "$before" = 0000000000000000000000000000000000000000 ] \
    || ! git cat-file -e "${before}^{commit}" 2>/dev/null; then
    echo "$ALL"
    exit 0
fi

files="$(git diff --name-only "$before" "$after")"
changed() { printf '%s\n' "$files" | grep -qE "$1"; }
shared='^(build\.gradle|settings\.gradle|gradle/|gradlew$)'

apps=()
if changed '^(collector|db|config)/' || changed "$shared"; then apps+=(collector); fi
if changed '^risk/' || changed "$shared"; then apps+=(risk); fi

out='['
sep=''
for a in "${apps[@]+"${apps[@]}"}"; do
    out="$out$sep\"$a\""
    sep=','
done
echo "$out]"
