#!/usr/bin/env bash
# deploy/gitops/check.sh 시험. 합성 값 파일로 맞는 것은 통과하고 틀린 것은 실패하는지 본다. 클러스터·네트워크를 쓰지 않는다(helm 필요).
#
#   bash deploy/gitops/test-check.sh
set -euo pipefail

cd "$(dirname "$0")"
CHECK="$(pwd)/check.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
SHA=0123456789abcdef0123456789abcdef01234567

make_case() {   # make_case <이름> [sed 식] : collector·risk 값 파일을 만들고 collector 쪽만 sed 로 바꾼다
    mkdir -p "$tmp/$1"
    for app in collector risk; do
        printf '# synthetic\nimage:\n  repository: ghcr.io/cloakingghost/futures-risk-ops-%s\n  tag: "%s"\n  pullPolicy: IfNotPresent\n' \
            "$app" "$SHA" > "$tmp/$1/$app.yaml"
    done
    if [ -n "${2:-}" ]; then sed -i -E "$2" "$tmp/$1/collector.yaml"; fi
}

run() { GITOPS_VALUES="$tmp/$1" bash "$CHECK" "${@:2}" >/dev/null 2>&1; }

make_case good
if ! run good; then
    GITOPS_VALUES="$tmp/good" bash "$CHECK" || true
    echo "FAIL: good values should pass" >&2
    exit 1
fi
echo "ok: good values pass"

make_case zeros "s/$SHA/0000000000000000000000000000000000000000/"
run zeros || { echo "FAIL: all-zero tag should pass without --released" >&2; exit 1; }
if run zeros --released; then echo "FAIL: all-zero tag should fail with --released" >&2; exit 1; fi
echo "ok: all-zero tag passes only before release"

make_case latest      's/^  tag: .*/  tag: "latest"/'
make_case short       "s/$SHA/0123456/"
make_case unquoted    "s/\"$SHA\"/$SHA/"
make_case other-repo  's/futures-risk-ops-collector/futures-risk-ops-risk/'
make_case always      's/IfNotPresent/Always/'
make_case extra-key   '$a replicas: 2'
make_case extra-image 's/^  pullPolicy: IfNotPresent$/  pullPolicy: IfNotPresent\n  digest: x/'
for c in latest short unquoted other-repo always extra-key extra-image; do
    if run "$c"; then echo "FAIL: '$c' should fail" >&2; exit 1; fi
    echo "ok: $c is rejected"
done
mkdir -p "$tmp/missing"
cp "$tmp/good/risk.yaml" "$tmp/missing/"
if run missing; then echo "FAIL: missing collector.yaml should fail" >&2; exit 1; fi
echo "ok: missing file is rejected"

echo "OK: gitops check tests passed"
