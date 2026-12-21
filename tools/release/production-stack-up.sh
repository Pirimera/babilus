#!/usr/bin/env bash
# Start the verified production profile. vLLM has its own isolated manual procedure.
set -euo pipefail
ROOT="$(cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")/../.." && pwd)"
if [[ $# == 0 ]]; then
  set -- up
fi
# Use the locked YAML parser in a bundle or a prepared checkout.
for python in "$ROOT/apps/training/.venv/bin/python" "$ROOT/tools/.venv/bin/python"; do
  if [[ -x "$python" ]]; then
    exec "$python" -I "$ROOT/tools/lib/release.py" "$@"
  fi
done
exec python3 -I "$ROOT/tools/lib/release.py" "$@"
