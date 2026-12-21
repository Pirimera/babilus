#!/usr/bin/env bash
# F2 closure checklist — rebuild gateway, verify stack, run extended smoke test.
set -euo pipefail

ROOT="$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)"
cd "${ROOT}"

if [[ ! -f .env ]]; then
  echo "ERROR: .env not found in ${ROOT}" >&2
  exit 1
fi

# shellcheck disable=SC1091
set -a && source .env && set +a

GW="${GATEWAY_URL:-http://127.0.0.1:3080}"

echo "==> [1/5] Rebuild gateway + job-consumer + ops-console"
docker compose --env-file .env -f deploy/compose/base.yaml build gateway job-consumer ops-console

echo "==> [2/5] Restart gateway stack"
docker compose --env-file .env -f deploy/compose/base.yaml up -d gateway job-consumer ops-console

echo "==> [3/5] Wait for gateway ready"
for _ in $(seq 1 30); do
  if curl -sf "${GW}/health" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

ready_json="$(curl -sf "${GW}/ready" || echo '{}')"
if echo "${ready_json}" | grep -q '"maintenance_mode":true'; then
  echo "WARN: maintenance_mode is ON — disabling before smoke test"
  curl -sf -X POST "${GW}/v1/admin/maintenance/enable" \
    -H "Authorization: Bearer ${PLATFORM_ADMIN_KEY}" \
    -H "Content-Type: application/json" \
    -d '{"enabled": false}' >/dev/null
fi

echo "==> [4/5] Extended smoke test (F1 + F2)"
python3 tools/diagnostics/smoke-test-stack.py

echo "==> [5/5] Training pipeline dry-run"
export DATABASE_URL="${DATABASE_URL/postgres:5432/127.0.0.1:5432}"
python3 tools/dev/sync-python.py training
TRAINING_DRY_RUN=true apps/training/.venv/bin/python tools/models/run-training-pipeline.py

echo ""
echo "F2 closure checks complete."
echo "Manual consumer checks:"
echo "  - Editor: Babilus rewrite → feedback in /settings/platform/brain/feedback"
echo "  - Voices: create/delete profile"
echo "  - Overview: Recent Activity shows server audit"
echo "  - Ops console: http://127.0.0.1:3090 (Queue, Audit, Models tabs)"
