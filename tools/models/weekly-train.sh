#!/usr/bin/env bash
set -euo pipefail

# Dataset preparation does not load a model or require a maintenance window.
SCRIPT_DIR="$(cd "$(dirname "$(realpath "$0")")" && pwd)"
# shellcheck source=../lib/common.sh
source "${SCRIPT_DIR}/../lib/common.sh"
ROOT="$(babilus_repo_root "${BASH_SOURCE[0]}")"
cd "${ROOT}"
# Keep the script, training package and interpreter on a single installed release.
exec 9>"$ROOT/.runtime.lock"
flock -n 9
babilus_load_env_file "$ROOT"

echo "==> Export feedback and prepare the training dataset"
TRAINING_MODE=heavy AUTO_PROMOTE=false exec "$ROOT/apps/training/.venv/bin/python" tools/models/run-training-pipeline.py
