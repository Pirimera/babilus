#!/usr/bin/env bash
# Host hardening — UFW + SSH. Run ONLY after Tailscale is verified working.
set -euo pipefail

DRY_RUN=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=true; shift ;;
    *) echo "Usage: $0 [--dry-run]"; exit 1 ;;
  esac
done

run() {
  if [[ "$DRY_RUN" == true ]]; then
    echo "[dry-run] $*"
  else
    echo ">> $*"
    eval "$@"
  fi
}

echo "==> Babilus host hardening"
if [[ "$DRY_RUN" == false ]]; then
  if ! tailscale status >/dev/null 2>&1; then
    echo "ERROR: Tailscale not connected. Install and verify before hardening."
    echo "Run: sudo ./deploy/networking/setup-tailscale.sh"
    exit 1
  fi
fi

# UFW
if command -v ufw >/dev/null 2>&1; then
  run "sudo ufw default deny incoming"
  run "sudo ufw default allow outgoing"
  run "sudo ufw allow in on tailscale0"
  # SSH only via Tailscale interface
  run "sudo ufw delete allow 22/tcp 2>/dev/null || true"
  run "sudo ufw allow in on tailscale0 to any port 22 proto tcp"
  run "sudo ufw --force enable"
  run "sudo ufw status verbose"
else
  echo "WARN: ufw not installed — sudo apt install ufw"
fi

# SSH hardening recommendations
SSHD_DROPIN="/etc/ssh/sshd_config.d/99-babilus-hardening.conf"
if [[ "$DRY_RUN" == true ]]; then
  echo "[dry-run] Would write ${SSHD_DROPIN}:"
  cat << 'EOF'
PermitRootLogin no
PasswordAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
ClientAliveInterval 300
ClientAliveCountMax 2
EOF
else
  echo "==> SSH hardening drop-in"
  sudo tee "$SSHD_DROPIN" > /dev/null << 'EOF'
# Babilus hardening — Tailscale required for SSH after UFW enable
PermitRootLogin no
PasswordAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
ClientAliveInterval 300
ClientAliveCountMax 2
EOF
  sudo sshd -t && sudo systemctl reload sshd
  echo "SSH config reloaded. Test Tailscale SSH before closing current session."
fi

echo ""
echo "==> Post-hardening: run ./tools/diagnostics/audit-device-security.sh"
