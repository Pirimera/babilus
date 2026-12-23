#!/usr/bin/env bash
set -euo pipefail

# Install model weights for a worker (registry-driven plan in tools/lib/model_install_plan.py).
#
# Usage: ./install-model.sh <model_type> <registry_model_id>
# Examples:
#   ./install-model.sh llm qwen3-30b-a3b
#   ./install-model.sh vlm qwen3-vl-8b
#   ./install-model.sh ocr paddleocr-vl-0.9b

MODEL_TYPE="${1:?model type required (llm|vlm|ocr|image_gen|tts|face)}"
MODEL_ID="${2:?registry model id required}"

SCRIPT_DIR="$(cd "$(dirname "$(realpath "$0")")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

if [[ -z "${BABILUS_DATA:-}" ]]; then
  if [[ -w /opt/babilus ]] 2>/dev/null; then
    BABILUS_DATA="/opt/babilus/data/models"
  else
    BABILUS_DATA="${REPO_ROOT}/data/models"
  fi
fi

export OLLAMA_CONTAINER="${OLLAMA_CONTAINER:-deploy-ollama-1}"

exec python3 "${REPO_ROOT}/tools/lib/model_install_plan.py" install \
  "${MODEL_TYPE}" \
  "${MODEL_ID}" \
  "${REPO_ROOT}" \
  "${BABILUS_DATA}" \
  "${OLLAMA_CONTAINER}"
