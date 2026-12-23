#!/usr/bin/env bash
# Scan saved images without exposing the Docker socket or registry credentials to Trivy.
set -euo pipefail

if [[ $# == 2 && $1 == oci && -f "$2/oci-layout" ]]; then
    mode=oci
    layout="oci:$(realpath "$2")"
elif [[ $# == 2 && $1 == batch && -d "$2" ]]; then
    mode=batch
    batch="$(realpath "$2")"
elif [[ $# == 2 && $1 == release && $2 =~ ^[a-z0-9][a-z0-9./_-]*@sha256:[0-9a-f]{64}$ ]]; then
    mode=release
elif [[ $# == 3 && $1 == rust ]]; then
    mode=rust
elif [[ $# == 1 && $1 == cargo ]]; then
    mode=cargo
elif [[ $# == 1 && $1 == stores ]]; then
    mode=stores
else
    echo "Usage: bash tools/ci/scan-images.sh oci DIR | batch DIR | release IMAGE@sha256:DIGEST | rust GATEWAY CONSUMER | cargo | stores" >&2
    exit 2
fi
cd "$(dirname "$0")/../.."
umask 077
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/cache" "$tmp/scan"
cp .trivyignore "$tmp/scan/"

scanner=aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
run=(docker run --rm --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges \
    --mount "type=bind,src=$tmp/cache,dst=/cache")
"${run[@]}" "$scanner" image --cache-dir /cache --download-db-only --no-progress

scan() {
    local target="$1"
    shift
    "${run[@]}" --network none --mount "type=bind,src=$tmp/scan,dst=/scan,readonly" \
        "$scanner" "$target" --cache-dir /cache --skip-db-update --no-progress \
        --ignorefile /scan/.trivyignore --severity HIGH,CRITICAL --exit-code 1 --scanners vuln "$@"
}

scan_index() {
    local arch platform digest archive
    if [[ $mode != release ]]; then
        skopeo inspect --raw "$layout" > "$tmp/index.json"
    else
        docker buildx imagetools inspect --raw "$ref" > "$tmp/index.json"
    fi
    # Reject unexpected or duplicate platforms, but allow BuildKit attestations.
    jq -e '
        [.manifests[] | select(.annotations["vnd.docker.reference.type"] != "attestation-manifest")
         | .platform.os + "/" + .platform.architecture] | sort == ["linux/amd64", "linux/arm64"]
    ' "$tmp/index.json" > /dev/null
    for arch in amd64 arm64; do
        platform="linux/$arch"
        digest="$(jq -er --arg arch "$arch" '
            [.manifests[] | select(.platform.os == "linux" and .platform.architecture == $arch)]
            | if length == 1 then .[0].digest else error("Expected one image for linux/" + $arch) end
        ' "$tmp/index.json")"
        [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]]
        echo "Scanning $platform ($digest)"
        archive="$tmp/scan/$arch.tar"
        if [[ $mode != release ]]; then
            skopeo --override-os linux --override-arch "$arch" copy "$layout" "docker-archive:$archive"
            test "$(skopeo inspect --format '{{.Os}}/{{.Architecture}}' "docker-archive:$archive")" = "$platform"
        else
            image="${ref%@*}@$digest"
            docker pull --platform "$platform" "$image"
            docker image save --output "$archive" "$image"
        fi
        scan image --platform "$platform" --input "/scan/$arch.tar" || status=1
        rm -f "$archive"
    done
}

status=0
if [[ $mode == cargo ]]; then
    cp Cargo.lock "$tmp/scan/"
    scan fs /scan/Cargo.lock
elif [[ $mode == stores ]]; then
    for store in valkey postgres; do
        docker image save --output "$tmp/scan/$store.tar" "babilus-ci-$store:test"
        scan image --input "/scan/$store.tar" || status=1
    done
elif [[ $mode != rust ]]; then
    if [[ $mode == batch ]]; then
        # One fresh Trivy DB per job. Only the current image is mounted into the scanner.
        for dir in "$batch"/*; do
            test -f "$dir/layout/oci-layout"
            echo "Checking ${dir##*/}"
            layout="oci:$dir/layout"
            scan_index
            digest="$(sha256sum "$tmp/index.json" | cut -d' ' -f1)"
            if [[ -f "$dir/index.sha256" ]]; then
                test "$(cat "$dir/index.sha256")" = "$digest"
            fi
            echo "$digest" > "$dir/index.sha256"
        done
    else
        ref=$2
        scan_index
    fi
else
    # Distroless runtime images omit the Rust manifest, so scan the lock file separately.
    cp Cargo.lock "$tmp/scan/"
    docker image save --output "$tmp/scan/gateway.tar" "$2"
    docker image save --output "$tmp/scan/consumer.tar" "$3"
    scan fs /scan/Cargo.lock || status=1
    scan image --input /scan/gateway.tar || status=1
    scan image --input /scan/consumer.tar || status=1
fi
exit "$status"
