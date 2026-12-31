#!/usr/bin/env bash
# Babilus device security audit — reports open ports, firewall, tunnel status.
set -euo pipefail

SAVE=false
OUTPUT=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --save) SAVE=true; shift ;;
    --output) OUTPUT="$2"; shift 2 ;;
    *) echo "Usage: $0 [--save] [--output FILE]"; exit 1 ;;
  esac
done

REPORT=$(mktemp)
WARN=0
FAIL=0

section() { echo "" >> "$REPORT"; echo "## $1" >> "$REPORT"; echo '```' >> "$REPORT"; }
endsection() { echo '```' >> "$REPORT"; }

warn() { echo "⚠️  $1" >> "$REPORT"; ((WARN++)) || true; }
fail() { echo "❌ $1" >> "$REPORT"; ((FAIL++)) || true; }
ok() { echo "✅ $1" >> "$REPORT"; }

{
  echo "# Babilus Device Security Audit"
  echo "Date: $(date -Iseconds)"
  echo "Hostname: $(hostname)"
} >> "$REPORT"

section "Network"
ip -4 addr show scope global 2>/dev/null >> "$REPORT" || echo "no global IP" >> "$REPORT"
endsection

section "Public listeners (0.0.0.0 / ::)"
PUBLIC_PORTS=$(ss -tlnH 2>/dev/null | awk '$4 !~ /127\.0\.0\.1:|127\.0\.0\.53|\[::1\]/ {print}' || true)
if [[ -n "$PUBLIC_PORTS" ]]; then
  echo "$PUBLIC_PORTS" >> "$REPORT"
  declare -A SEEN=()
  while read -r line; do
    port=$(echo "$line" | sed -E 's/.*:([0-9]+)$/\1/')
    [[ -n "${SEEN[$port]:-}" ]] && continue
    SEEN[$port]=1
    case "$port" in
      22) warn "SSH open on all interfaces (port 22) — restrict to Tailscale after setup" ;;
      3080|3082|3090|3091) fail "Babilus port $port on public interface — must be 127.0.0.1 only" ;;
      6379) fail "Redis $port public — must be internal Docker network only" ;;
      53) ok "DNS stub (expected)" ;;
      *) warn "Unexpected public port $port — bind to 127.0.0.1 or remove publish" ;;
    esac
  done <<< "$PUBLIC_PORTS"
else
  ok "No public listeners detected"
fi
endsection

section "Localhost listeners (127.0.0.1)"
ss -tlnH 2>/dev/null | awk '$4 ~ /127\.0\.0\.1:/{print}' | head -20 >> "$REPORT" || true
endsection

section "Firewall (UFW)"
if command -v ufw >/dev/null 2>&1; then
  UFW_OUT=$(sudo ufw status verbose 2>/dev/null || ufw status verbose 2>/dev/null || echo "cannot read")
  echo "$UFW_OUT" >> "$REPORT"
  if echo "$UFW_OUT" | grep -q "Status: active"; then
    ok "UFW active"
  elif echo "$UFW_OUT" | grep -q "Status: inactive"; then
    warn "UFW inactive — enable after Tailscale + cloudflared"
  else
    warn "UFW status unknown"
  fi
else
  warn "UFW not installed"
fi
endsection

section "cloudflared"
if command -v cloudflared >/dev/null 2>&1; then
  cloudflared --version >> "$REPORT" 2>&1
  if systemctl is-active cloudflared >/dev/null 2>&1; then
    ok "cloudflared service active"
  else
    warn "cloudflared installed but service not active"
  fi
else
  fail "cloudflared not installed"
fi
endsection

section "Tailscale"
if command -v tailscale >/dev/null 2>&1; then
  tailscale version >> "$REPORT" 2>&1
  if tailscale status >/dev/null 2>&1; then
    tailscale status >> "$REPORT" 2>&1
    ok "Tailscale connected"
  else
    warn "Tailscale installed but not connected"
  fi
else
  fail "Tailscale not installed"
fi
endsection

section "Docker public port bindings"
if command -v docker >/dev/null 2>&1; then
  docker ps --format '{{.Names}}: {{.Ports}}' 2>/dev/null | grep -E '0\.0\.0\.0:' >> "$REPORT" || echo "(none)" >> "$REPORT"
  PUBLIC_DOCKER=$(docker ps --format '{{.Ports}}' 2>/dev/null | grep -c '0.0.0.0:' || true)
  if [[ "$PUBLIC_DOCKER" -gt 0 ]]; then
    fail "$PUBLIC_DOCKER container(s) with 0.0.0.0 port bindings"
  else
    ok "No Docker containers with public port bindings"
  fi
else
  echo "docker not available" >> "$REPORT"
fi
endsection

section "Egress connectivity"
for url in https://cloudflare.com https://ghcr.io https://github.com; do
  code=$(curl -s --max-time 5 -o /dev/null -w '%{http_code}' "$url" 2>/dev/null || echo "FAIL")
  echo "$url → $code" >> "$REPORT"
  if [[ "$code" == "FAIL" ]]; then
    warn "Cannot reach $url — check egress whitelist"
  fi
done
endsection

section "Secrets & paths"
for path in /opt/babilus/.env /opt/babilus/.job-keys.env /opt/babilus/.console-keys.env /opt/babilus/cloudflared/credentials.json; do
  if [[ -f "$path" ]]; then
    perm=$(stat -c '%a' "$path")
    echo "$path permissions: $perm" >> "$REPORT"
    if [[ "$perm" != "600" ]]; then
      warn "$path should be chmod 600 (current: $perm)"
    else
      ok "$path permissions OK"
    fi
  else
    echo "$path: not found" >> "$REPORT"
  fi
done
endsection

section "Summary"
echo "Warnings: $WARN" >> "$REPORT"
echo "Failures: $FAIL" >> "$REPORT"
endsection

cat "$REPORT"

if [[ "$SAVE" == true ]]; then
  DEST="${OUTPUT:-/opt/babilus/logs/audit-$(date +%Y%m%d-%H%M%S).md}"
  mkdir -p "$(dirname "$DEST")"
  cp "$REPORT" "$DEST"
  echo ""
  echo "Report saved: $DEST"
fi

rm -f "$REPORT"
exit $([[ $FAIL -gt 0 ]] && echo 1 || echo 0)
