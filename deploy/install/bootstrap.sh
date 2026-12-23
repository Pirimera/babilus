#!/usr/bin/env bash
set -euo pipefail

# First-time device setup for /opt/babilus (fresh install)
TARGET="${BABILUS_ROOT:-/opt/babilus}"
SCRIPT_DIR="$(cd "$(dirname "$(realpath "$0")")" && pwd)"
# shellcheck source=../../tools/lib/common.sh
source "${SCRIPT_DIR}/../../tools/lib/common.sh"
# shellcheck source=../../tools/lib/install-runtime-bundle.sh
source "${SCRIPT_DIR}/../../tools/lib/install-runtime-bundle.sh"
REPO_ROOT="$(babilus_repo_root "${BASH_SOURCE[0]}")"

RELEASE_FILE="${1:-$REPO_ROOT/release.env}"
if [[ -e "$TARGET/current/portable.json" || -e "$TARGET/portable.json" ]]; then
  echo "Use the portable upgrade command for this installation." >&2
  exit 1
fi
python3 "$REPO_ROOT/tools/lib/release.py" verify "$(git -C "$REPO_ROOT" rev-parse HEAD)" "$RELEASE_FILE"

echo "==> Babilus bootstrap → ${TARGET}"
echo "    Follow docs/deployment/fresh-install.md for full setup"

sudo mkdir -p "${TARGET}"/{config/tenants,config/prompts,config/schemas,config/voices,data/{models,datasets,face,voice-profiles},logs,cloudflared}
sudo chown -R "${USER}:${USER}" "${TARGET}"

exec 9>"$TARGET/.runtime.lock"
flock -n 9

# Config (platform YAML — committed in repo)
cp -n "${REPO_ROOT}/.env.example" "${TARGET}/.env.example"
cp -rn "${REPO_ROOT}/config/"* "${TARGET}/config/" 2>/dev/null || true
# Cloudflare tunnel template → device path only (never repo-root cloudflared/)
cp -n "${REPO_ROOT}/deploy/networking/cloudflared/config.yml.example" "${TARGET}/cloudflared/"

chmod 600 "${TARGET}/.env.example" 2>/dev/null || true

# A reinstall must never silently replace the key used by existing jobs.
if [[ ! -e "$TARGET/.env" ]]; then
  python3 "$REPO_ROOT/deploy/install/init-job-keys.py" "$TARGET"
fi

babilus_install_release "$TARGET" "$REPO_ROOT" "$RELEASE_FILE"

echo ""
echo "==> Bootstrap complete"
echo ""
echo "Next (see docs/deployment/fresh-install.md):"
echo "  cp ${TARGET}/.env.example ${TARGET}/.env"
echo "  chmod 600 ${TARGET}/.env"
echo "  # Edit secrets, then:"
echo "  ${TARGET}/tools/release/production-stack-up.sh"
if [[ -x "$TARGET/apps/training/.venv/bin/python" ]]; then
  echo "  # Weekly train (after systemd install): ${TARGET}/tools/models/weekly-train.sh"
fi
