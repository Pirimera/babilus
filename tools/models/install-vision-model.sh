#!/usr/bin/env bash
# Download the vision model for the vllm-vlm service. It starts nothing.
set -euo pipefail

if (($# != 1)) || [[ ! $1 =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
    echo "Usage: bash tools/models/install-vision-model.sh COMPOSE_PROJECT" >&2
    exit 2
fi
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
image="$(sed -n 's/^    image: \(vllm\/vllm-openai@sha256:[0-9a-f]\{64\}\)$/\1/p' "$root/deploy/compose/vision-vllm.yaml")"
[[ -n $image ]] || { echo 'Missing the pinned vLLM image' >&2; exit 1; }
volume="$1_vllm_vision"
docker volume inspect "$volume" >/dev/null 2>&1 || docker volume create \
    --label "com.docker.compose.project=$1" --label com.docker.compose.volume=vllm_vision "$volume" >/dev/null
docker run --rm --user 0:0 --cap-drop ALL --security-opt no-new-privileges:true \
    --mount "type=volume,src=$volume,dst=/models" \
    --mount "type=bind,src=$root/deploy/vllm/fetch_model.py,dst=/opt/fetch_model.py,readonly" \
    --mount "type=bind,src=$root/deploy/vllm/vision-model.json,dst=/opt/vision-model.json,readonly" \
    --entrypoint python3 "$image" -I /opt/fetch_model.py /opt/vision-model.json /models
