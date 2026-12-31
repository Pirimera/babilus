# Tailscale — Admin Erişimi

DevOps ve on-call için Zero Trust admin kanalı. Public API için Cloudflare Tunnel kullanılır; Tailscale **sadece yönetim** içindir.

## Kurulum

```bash
sudo ./deploy/networking/setup-tailscale.sh
```

### 1. Tailscale admin console

1. Tags oluştur: `tag:babilus-device`, `tag:babilus-admin`
2. ACL uygula: `deploy/networking/tailscale/acl.json.example`
3. One-time auth key oluştur (Reusable: No, Tags: `tag:babilus-device`)

### 2. Cihazda bağlan

```bash
sudo tailscale up \
  --auth-key=tskey-auth-XXXX \
  --hostname=babilus \
  --advertise-tags=tag:babilus-device \
  --accept-routes=false \
  --shields-up
```

**Önemli:**
- `--advertise-routes` kullanma (subnet router yok)
- `--accept-routes=false` — kurumsal ağ route'ları alınmaz

### 3. Admin kullanıcıları

Her admin Tailscale hesabına `tag:babilus-admin` atanır (admin console'dan).

### 4. Erişim testi

```bash
# Admin makineden
tailscale ping babilus
ssh babilus@babilus

# Console (onaylı SSH tüneli üzerinden)
ssh -L 3091:127.0.0.1:3091 babilus@babilus
# Console http://127.0.0.1:3091/ ve oturumsuz durum sayfası http://127.0.0.1:3091/status
```

## SSH hardening (Tailscale sonrası)

Tailscale erişimi doğrulandıktan sonra:

```bash
sudo ./deploy/install/harden-host.sh --dry-run
sudo ./deploy/install/harden-host.sh
```

Bu script:
- UFW: default deny inbound, allow tailscale0
- SSH: password auth kapalı, root login kapalı

**Mevcut SSH oturumunu kapatmadan önce yeni Tailscale SSH bağlantısını test et.**

## ACL özeti

| Kaynak | Hedef | Port | Amaç |
|--------|-------|------|------|
| `tag:babilus-admin` | `tag:babilus-device` | 22 | SSH |

Console yalnızca cihazdaki `127.0.0.1:3091` adresini dinler. SSH tüneli için ACL'de 3091 portunu açmak gerekmez. Özel HTTPS erişimi için [Console kılavuzundaki](../../../docs/operations/runbook.md#console-accounts) Tailscale Serve adımlarını ve seçilen HTTPS portunun erişim kurallarını ayrıca onaylayın. `/status` aynı adres üzerinden oturum açmadan çalışır.

## IT notu

Tailscale outbound-only çalışır (`*.tailscale.com`, `*.tailscale.io` egress 443). Inbound firewall kuralı gerekmez.

## Sorun giderme

```bash
tailscale status
tailscale netcheck
sudo tailscale up --reset
```
