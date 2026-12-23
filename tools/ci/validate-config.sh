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

"$PYTHON" - <<'PY'
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from tools.ci.catalog import collect_config_issues

issues = collect_config_issues()
if issues:
    for issue in issues:
        print(issue)
    raise SystemExit(1)
profiles = Path("deploy/profiles")
schema = json.loads((profiles / "schema.json").read_text())
Draft202012Validator.check_schema(schema)
validator = Draft202012Validator(schema)
for name in ("cpu-cloud", "cpu-remote", "nvidia-single", "nvidia-workstation", "nvidia-rented", "nvidia-multi"):
    validator.validate(json.loads((profiles / f"{name}.json").read_text()))
print("config validation OK")
PY

"$PYTHON" -m unittest discover -s tools/lib -p 'test_*.py' -q
"$PYTHON" -m unittest discover -s tools/ci -p 'test_*.py' -q
