#!/usr/bin/env bash
# 2단계 설치 시험용 도구(kubectl, helm, k3d)를 내려받아 /usr/local/bin 에 둔다. Codespaces·리눅스 전용(U9).
# 버전과 sha256 을 여기에 고정한다. 값이 다르면 설치하지 않는다. 버전은 이 저장소를 확인한 판이다(docs/install-test.md).
#
#   bash .devcontainer/install-k8s-tools.sh
set -euo pipefail

KUBECTL_VERSION=v1.32.5
HELM_VERSION=v4.3.2
K3D_VERSION=v5.9.0

[ "$(uname -s)" = Linux ] || { echo "ERROR: Linux only (Codespaces)" >&2; exit 1; }
case "$(uname -m)" in
    x86_64)
        arch=amd64
        kubectl_sum=aaa7e6ff3bd28c262f2d95c8c967597e097b092e9b79bcb37de699e7488e3e7b
        helm_sum=d1c0278d46beab79582d7e50f5b3dc206944ba8e577cde618513fd07daa53983
        k3d_sum=06d8f25bc3a971c4eb29e0ff08429b180402db0f4dec838c9eac427e296800a0
        ;;
    aarch64 | arm64)
        arch=arm64
        kubectl_sum=9edee84103e63c40a37cd15bd11e04e7835f65cb3ff5a50972058ffc343b4d96
        helm_sum=df31cb61680ef728f82c770e5280dd565617bee6b039d37e85c677288be4bbb0
        k3d_sum=03cde5cf23e6e8e67de5a039ecf26e5b85aca82fba3e5d13dadf904cd218a250
        ;;
    *) echo "ERROR: unsupported machine: $(uname -m)" >&2; exit 1 ;;
esac

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
fetch() { # fetch <url> <파일> <sha256>
    curl -fsSL --retry 3 -o "$work/$2" "$1"
    echo "$3  $work/$2" | sha256sum -c - >/dev/null || { echo "ERROR: checksum mismatch: $1" >&2; exit 1; }
}
SUDO=""
[ "$(id -u)" = 0 ] || SUDO=sudo

fetch "https://dl.k8s.io/release/$KUBECTL_VERSION/bin/linux/$arch/kubectl" kubectl "$kubectl_sum"
fetch "https://get.helm.sh/helm-$HELM_VERSION-linux-$arch.tar.gz" helm.tar.gz "$helm_sum"
fetch "https://github.com/k3d-io/k3d/releases/download/$K3D_VERSION/k3d-linux-$arch" k3d "$k3d_sum"
tar -xzf "$work/helm.tar.gz" -C "$work" "linux-$arch/helm"

$SUDO install -m 0755 "$work/kubectl" "$work/k3d" "$work/linux-$arch/helm" /usr/local/bin/
echo "installed: kubectl $KUBECTL_VERSION, helm $HELM_VERSION, k3d $K3D_VERSION"
