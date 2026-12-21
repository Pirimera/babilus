#!/usr/bin/env bash
set -euo pipefail

# Install every model in config/models/registry.yaml, in file order.
# Logs to data/models/install-all.log by default.

SCRIPT_DIR="$(cd "$(dirname "$(realpath "$0")")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
INSTALL_SCRIPT="${SCRIPT_DIR}/install-model.sh"
LOG_FILE="${INSTALL_LOG:-${REPO_ROOT}/data/models/install-all.log}"

mkdir -p "$(dirname "${LOG_FILE}")"

echo "=== Babilus model install started: $(date -Iseconds) ===" | tee -a "${LOG_FILE}"

mapfile -t ENTRIES < <(python3 "${REPO_ROOT}/tools/lib/load_registry.py" list "${REPO_ROOT}")

TOTAL="${#ENTRIES[@]}"
INDEX=0

for entry in "${ENTRIES[@]}"; do
  INDEX=$((INDEX + 1))
  FAMILY="${entry%%$'\t'*}"
  MODEL_ID="${entry#*$'\t'}"
  echo "" | tee -a "${LOG_FILE}"
  echo ">>> [${INDEX}/${TOTAL}] ${FAMILY} / ${MODEL_ID}" | tee -a "${LOG_FILE}"
  if bash "${INSTALL_SCRIPT}" "${FAMILY}" "${MODEL_ID}" 2>&1 | tee -a "${LOG_FILE}"; then
    echo ">>> OK: ${MODEL_ID}" | tee -a "${LOG_FILE}"
  else
    echo ">>> FAILED: ${MODEL_ID} (continuing with next model)" | tee -a "${LOG_FILE}"
  fi
done

echo "" | tee -a "${LOG_FILE}"
echo "=== Install finished: $(date -Iseconds) ===" | tee -a "${LOG_FILE}"
echo "Log: ${LOG_FILE}"
