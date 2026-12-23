#!/usr/bin/env bash
# Scaffold a new Babilus inference worker (see .agents/skills/add-worker/SKILL.md).
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <worker-name> [port]" >&2
  exit 1
fi

NAME="$1"
PORT="${2:-8090}"
SERVICE_NAME="${NAME}-service"
MOCK_ENV="$(echo "$NAME" | tr '[:lower:]-' '[:upper:]_')_MOCK"
ROOT="$(cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")/../.." && pwd)"
WORKER_DIR="$ROOT/workers/$NAME"

if [[ -e "$WORKER_DIR" ]]; then
  echo "ERROR: worker already exists: $WORKER_DIR" >&2
  exit 1
fi

mkdir -p "$WORKER_DIR/src"

cat > "$WORKER_DIR/pyproject.toml" <<EOF
[project]
name = "babilus-${NAME}"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["babilus-shared[web]==0.1.0", "fastapi>=0.118.0", "uvicorn[standard]>=0.32.0"]

[project.optional-dependencies]
dev = ["pytest>=8.3.0", "ruff>=0.8.0"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src"]

[tool.pytest.ini_options]
testpaths = [".", "../tests/test_contract.py"]
EOF

cat > "$WORKER_DIR/src/main.py" <<EOF
"""${SERVICE_NAME} — inference worker."""

from __future__ import annotations

from babilus_shared import app_factory, responses

SERVICE = "${SERVICE_NAME}"
app, MOCK = app_factory.create_worker_app(service=SERVICE, mock_env="${MOCK_ENV}")


@app.post("/infer")
async def infer(payload: dict[str, object]) -> dict[str, object]:
    if MOCK:
        return responses.mock_completed(SERVICE)
    return responses.failed(SERVICE, "not implemented")
EOF

echo "Created $WORKER_DIR"
echo "Next steps:"
echo "  1. Add entry to workers/worker-images.yaml (port ${PORT})"
echo "  2. Wire deploy/compose/*.yaml with build args WORKER=${NAME} PORT=${PORT}"
echo "  3. Run uv lock --python 3.11 and review the new package in uv.lock"
echo "  4. Run python3 tools/dev/sync-python.py training and apps/training/.venv/bin/python tools/ci/python_images.py ${NAME}"
echo "  5. Implement infer() in src/main.py"
