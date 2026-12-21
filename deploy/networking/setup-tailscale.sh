#!/usr/bin/env bash
# Install Tailscale for Babilus admin access (SSH, ops console).
set -euo pipefail

echo "==> Babilus Tailscale setup"

if ! command -v tailscale >/dev/null 2>&1; then
  echo "==> Installing Tailscale..."
  curl -fsSL https://tailscale.com/install.sh | sh
fi

tailscale version

echo ""
echo "==> Authenticate (use one-time auth key from Tailscale admin console):"
echo ""
echo "  sudo tailscale up \\"
echo "    --auth-key=<TS_AUTHKEY> \\"
echo "    --hostname=brain \\"
echo "    --advertise-tags=tag:brain-device \\"
echo "    --accept-routes=false \\"
echo "    --shields-up"
echo ""
echo "  # Do NOT use --advertise-routes (no subnet router)"
echo ""
echo "==> Tag admins with tag:brain-admin in Tailscale ACL"
echo "==> Apply ACL from deploy/networking/tailscale/acl.json.example"
echo ""
echo "==> Test access:"
echo "  tailscale status"
echo "  ssh brain@<tailscale-ip>"
echo "  curl http://127.0.0.1:3090  # ops console (via SSH tunnel or tailscale SSH)"
echo ""
echo "See deploy/networking/tailscale/README.md for ACL and SSH hardening."
