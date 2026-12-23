#!/usr/bin/env bash
# Fail when removed legacy config artifacts reappear.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=../lib/common.sh
source "${SCRIPT_DIR}/../lib/common.sh"
# shellcheck source=../lib/install-runtime-bundle.sh
source "${SCRIPT_DIR}/../lib/install-runtime-bundle.sh"
ROOT="$(babilus_repo_root "${BASH_SOURCE[0]}")"
CONFIG="$ROOT/config"

echo "Checking config legacy cleanup..."

if [[ -f "$CONFIG/cloud-providers.yaml" ]]; then
  echo "ERROR: config/cloud-providers.yaml was removed — migrate to config/providers/registry.yaml" >&2
  exit 1
fi

if grep -Eq '^(task_cloud_routing|vision_task_routing|vision_task_fallback|vision_cloud_models|sync_task_routing|fallback_order):' "$CONFIG/providers/registry.yaml" 2>/dev/null; then
  echo "ERROR: Move task order and cloud fallback configuration to config/models/routing.yaml" >&2
  exit 1
fi

if [[ ! -f "$CONFIG/models/routing.yaml" ]]; then
  echo "ERROR: config/models/routing.yaml required (split models layout)" >&2
  exit 1
fi

if [[ ! -f "$CONFIG/prompts/catalog.yaml" ]]; then
  echo "ERROR: config/prompts/catalog.yaml required" >&2
  exit 1
fi

for orphan in feed_classify.v1.json feed_enrich.v1.json; do
  if [[ -f "$CONFIG/schemas/$orphan" ]]; then
    echo "ERROR: orphan schema $orphan — use content_*.v1.json via schema_registry aliases" >&2
    exit 1
  fi
done

if [[ ! -f "$CONFIG/README.md" ]]; then
  echo "ERROR: config/README.md missing — see config refactor C-6" >&2
  exit 1
fi

if [[ -d "$ROOT/cloudflared" ]]; then
  echo "ERROR: repo-root cloudflared/ must not exist — use BABILUS_ROOT/cloudflared/ on the device (see deploy/networking/cloudflared/README.md)" >&2
  exit 1
fi

if [[ ! -f "$ROOT/tools/README.md" ]]; then
  echo "ERROR: tools/README.md missing" >&2
  exit 1
fi

if ! babilus_verify_runtime_bundle_manifest "$ROOT"; then
  exit 1
fi

echo "config legacy cleanup OK"
