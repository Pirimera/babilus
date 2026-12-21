#!/usr/bin/env bash
# Isolated vLLM boot for single-GPU / unified-memory hosts (GB10).
#
# Problem: vLLM first boot compiles FlashInfer MoE kernels + loads ~57GB weights.
# Running Ollama, TTS, SDXL, VLM concurrently causes GPU/RAM OOM and device freeze.
#
# Solution:
#   1. Stop all GPU-heavy services (Ollama, generation, other vLLM servers)
#   2. Start ONLY vllm-llm (or vllm-vlm) with conservative memory flags
#   3. Persist compile caches in Docker volumes (second boot is much faster)
#   4. Promote llm-service to LLM_ENGINE=auto only after /health OK
#   5. Restart Ollama for fallback; generation stays stopped until manually started
#
# Usage:
#   ./tools/models/vllm-isolated-boot.sh llm          # boot LLM vLLM + promote worker
#   ./tools/models/vllm-isolated-boot.sh llm --no-promote
#   ./tools/models/vllm-isolated-boot.sh vlm
#   ./tools/models/vllm-isolated-boot.sh status
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=../lib/common.sh
source "${SCRIPT_DIR}/../lib/common.sh"
ROOT="$(brain_repo_root "${BASH_SOURCE[0]}")"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-deploy}"
ENV_FILE="$(brain_env_file "$ROOT")"

TARGET="${1:-llm}"
PROMOTE=true
if [[ "${2:-}" == "--no-promote" ]]; then
  PROMOTE=false
fi

COMPOSE=(docker compose --project-name "$COMPOSE_PROJECT")
if [[ -f "$ENV_FILE" ]]; then
  COMPOSE+=(--env-file "$ENV_FILE")
fi
COMPOSE+=(
  -f "$ROOT/deploy/compose/inference.yaml"
  -f "$ROOT/deploy/compose/gpu.yaml"
  -f "$ROOT/deploy/compose/vllm.yaml"
)

log() { printf '[vllm-boot] %s\n' "$*"; }

container_name() {
  echo "${COMPOSE_PROJECT}-${1}-1"
}

is_running() {
  docker inspect -f '{{.State.Running}}' "$(container_name "$1")" 2>/dev/null | grep -qx true
}

stop_gpu_heavy() {
  local svc c
  for svc in ollama vlm-service tts-service image-gen-service vllm-vlm vllm-llm face-service; do
    c="$(container_name "$svc")"
    if docker inspect "$c" >/dev/null 2>&1; then
      if docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null | grep -qx true; then
        log "Stopping $svc ..."
        docker stop "$c" >/dev/null 2>&1 || true
      fi
    fi
  done
}

wait_vllm_health() {
  local svc="$1" port="$2"
  local c timeout_s elapsed=0
  c="$(container_name "$svc")"
  timeout_s="${VLLM_BOOT_TIMEOUT:-2400}"
  log "Waiting for $svc health (timeout ${timeout_s}s) ..."
  while (( elapsed < timeout_s )); do
    if ! docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null | grep -qx true; then
      log "ERROR: $svc container exited"
      docker logs "$c" 2>&1 | tail -40
      return 1
    fi
    if docker exec "$c" python3 -c "
import urllib.request
urllib.request.urlopen('http://127.0.0.1:${port}/health', timeout=5)
" >/dev/null 2>&1; then
      log "$svc is healthy"
      return 0
    fi
    sleep 15
    elapsed=$((elapsed + 15))
    docker logs "$c" 2>&1 | rg -i 'Loading safetensors|ERROR|ValueError|flashinfer|Uvicorn' | tail -2 || true
  done
  log "ERROR: timed out waiting for $svc"
  docker logs "$c" 2>&1 | tail -30
  return 1
}

promote_llm_engine() {
  log "Promoting llm-service → LLM_ENGINE=auto (uses vLLM when healthy, else Ollama)"
  LLM_ENGINE=auto VLLM_LLM_URL=http://vllm-llm:8000/v1 \
    "${COMPOSE[@]}" --profile inference up -d --force-recreate llm-service
  docker start "$(container_name ollama)" >/dev/null 2>&1 || \
    "${COMPOSE[@]}" --profile inference up -d ollama
}

promote_vlm_engine() {
  log "Promoting vlm-service → VLM_ENGINE=auto"
  VLM_ENGINE=auto VLLM_VLM_URL=http://vllm-vlm:8001/v1 \
    "${COMPOSE[@]}" --profile inference up -d --force-recreate vlm-service
}

show_status() {
  log "Container status:"
  docker ps -a --filter "name=${COMPOSE_PROJECT}-" --format 'table {{.Names}}\t{{.Status}}' | head -20
  for svc in vllm-llm vllm-vlm llm-service ollama; do
    local c
    c="$(container_name "$svc")"
    if docker inspect "$c" >/dev/null 2>&1; then
      log "$svc: $(docker inspect -f '{{.State.Status}}' "$c")"
    fi
  done
}

case "$TARGET" in
  status)
    show_status
    exit 0
    ;;
  llm)
    VLLM_SERVICE=vllm-llm
    VLLM_PORT=8000
    ;;
  vlm)
    VLLM_SERVICE=vllm-vlm
    VLLM_PORT=8001
    ;;
  *)
    echo "Usage: $0 {llm|vlm|status} [--no-promote]" >&2
    exit 2
    ;;
esac

export VLLM_GPU_MEMORY_UTIL="${VLLM_GPU_MEMORY_UTIL:-0.50}"
export VLLM_MAX_MODEL_LEN="${VLLM_MAX_MODEL_LEN:-4096}"

log "=== Isolated vLLM boot: $TARGET ==="
log "GPU util=$VLLM_GPU_MEMORY_UTIL max_len=$VLLM_MAX_MODEL_LEN"

stop_gpu_heavy

log "Starting $VLLM_SERVICE (compile caches persist in Docker volumes) ..."
VLLM_GPU_MEMORY_UTIL="$VLLM_GPU_MEMORY_UTIL" VLLM_MAX_MODEL_LEN="$VLLM_MAX_MODEL_LEN" \
  "${COMPOSE[@]}" --profile vllm up -d "$VLLM_SERVICE"

if ! wait_vllm_health "$VLLM_SERVICE" "$VLLM_PORT"; then
  log "Boot failed — stack left on Ollama. Fix logs above, then retry."
  log "Rollback: ./tools/models/vllm-isolated-stop.sh"
  exit 1
fi

if [[ "$PROMOTE" == true ]]; then
  if [[ "$TARGET" == llm ]]; then
    promote_llm_engine
  else
    promote_vlm_engine
  fi
fi

log "=== Done ==="
log "Generation (TTS/SDXL) remains stopped — start on demand:"
log "  docker compose ... --profile generation up -d tts-service image-gen-service"
log "Ollama restarted as fallback for LLM_ENGINE=auto"
show_status
