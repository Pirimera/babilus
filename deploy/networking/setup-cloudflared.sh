#!/usr/bin/env bash
# Install and configure cloudflared for Babilus public API tunnel.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)"
BABILUS_ROOT="${BABILUS_ROOT:-/opt/babilus}"
CF_DIR="${BABILUS_ROOT}/cloudflared"
CONFIG="${CF_DIR}/config.yml"
CREDS="${CF_DIR}/credentials.json"
TEMPLATE="${REPO_ROOT}/deploy/networking/cloudflared/config.yml.example"

echo "==> Babilus cloudflared setup"
echo "    Root: ${BABILUS_ROOT}"
echo "    Template: ${TEMPLATE}"

if [[ ! -f "$TEMPLATE" ]]; then
  echo "ERROR: missing ${TEMPLATE} — run from a full babilus checkout" >&2
  exit 1
fi

# Install cloudflared (Debian/Ubuntu aarch64)
if ! command -v cloudflared >/dev/null 2>&1; then
  echo "==> Installing cloudflared..."
  ARCH=$(dpkg --print-architecture 2>/dev/null || uname -m)
  case "$ARCH" in
    amd64|x86_64) CF_ARCH=amd64 ;;
    arm64|aarch64) CF_ARCH=arm64 ;;
    *) echo "Unsupported arch: $ARCH"; exit 1 ;;
  esac
  CF_DEB="/tmp/cloudflared.deb"
  curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${CF_ARCH}.deb" -o "$CF_DEB"
  sudo dpkg -i "$CF_DEB"
  rm -f "$CF_DEB"
fi

cloudflared --version

sudo mkdir -p "$CF_DIR"
sudo chown root:root "$CF_DIR"
sudo chmod 700 "$CF_DIR"

if [[ ! -f "$CONFIG" ]]; then
  echo "==> Creating ${CONFIG} from repo template"
  sudo cp "$TEMPLATE" "$CONFIG"
  sudo chmod 600 "$CONFIG"
  echo "    Edit tunnel ID, hostname, and copy credentials to ${CREDS}"
else
  echo "==> Config already exists: ${CONFIG} (unchanged)"
fi

echo ""
echo "==> Manual steps (Cloudflare Zero Trust dashboard):"
echo "  1. cloudflared tunnel login"
echo "  2. cloudflared tunnel create babilus"
echo "  3. cloudflared tunnel route dns babilus babilus-api.example.com"
echo "  4. Copy tunnel credentials to ${CREDS}"
echo "  5. Update ${CONFIG} with tunnel ID and hostname"
echo "  6. Configure Cloudflare Access policy (SSO + MFA)"
echo "  7. Enable WAF rate limiting"
echo ""
echo "==> Install systemd service:"
echo "  sudo cp ${REPO_ROOT}/deploy/systemd/cloudflared.service /etc/systemd/system/"
echo "  sudo systemctl daemon-reload"
echo "  sudo systemctl enable --now cloudflared"
echo ""
echo "Do not create cloudflared/ under the git clone — config lives only under ${BABILUS_ROOT}."
echo "See deploy/networking/cloudflared/README.md for full guide."
