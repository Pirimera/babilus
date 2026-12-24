#!/usr/bin/env bash
# Validate config/models/* ↔ config/providers/registry.yaml cross-references.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=../lib/common.sh
source "${SCRIPT_DIR}/../lib/common.sh"
ROOT="$(babilus_repo_root "${BASH_SOURCE[0]}")"

python3 "$ROOT/tools/dev/sync-python.py" tools --dev
PYTHON="$ROOT/tools/.venv/bin/python"
cd "$ROOT"

"$PYTHON" -m tools.ci.validate_config

"$PYTHON" -m unittest discover -s tools/lib -p 'test_*.py' -q
"$PYTHON" -m unittest discover -s tools/ci -p 'test_*.py' -q
