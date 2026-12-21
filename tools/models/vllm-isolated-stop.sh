#!/usr/bin/env bash
# Roll back vLLM cutover — stop vLLM servers, restore Ollama-only inference.
#
# Usage: ./tools/models/vllm-isolated-stop.sh [llm|vlm|all]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=../lib/common.sh
source "${SCRIPT_DIR}/../lib/common.sh"
ROOT="$(brain_repo_root "${BASH_SOURCE[0]}")"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-deploy}"
TARGET="${1:-all}"

stop_one() {
  local svc="$1"
  local c="${COMPOSE_PROJECT}-${svc}-1"
  if docker inspect "$c" >/dev/null 2>&1; then
    echo "[vllm-stop] stopping $svc"
    docker stop "$c" >/dev/null 2>&1 || true
  fi
}

case "$TARGET" in
  llm) stop_one vllm-llm ;;
  vlm) stop_one vllm-vlm ;;
  all)
    stop_one vllm-llm
    stop_one vllm-vlm
    ;;
  *) echo "Usage: $0 [llm|vlm|all]" >&2; exit 2 ;;
esac

ENV_FILE="$(brain_env_file "$ROOT")"

COMPOSE=(docker compose --project-name "$COMPOSE_PROJECT")
if [[ -f "$ENV_FILE" ]]; then
  COMPOSE+=(--env-file "$ENV_FILE")
fi
COMPOSE+=(-f "$ROOT/deploy/compose/inference.yaml")

echo "[vllm-stop] restoring LLM_ENGINE=ollama"
LLM_ENGINE=ollama VLM_ENGINE=ollama \
  "${COMPOSE[@]}" --profile inference up -d --force-recreate llm-service vlm-service ollama

echo "[vllm-stop] done — inference on Ollama"
