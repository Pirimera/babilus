# Cihaz Güvenliği ve Ağ Erişimi

> Kurumsal ağda outbound-only erişim modeli.
> **Sıfır kurulum:** `docs/deployment/fresh-install.md` — bu dosyayı baştan sona takip et.

## Temel ilke

**Kurumsal firewall'a inbound kural eklenmez.** Port forwarding, DMZ veya NAT yok.

```
İnternet/tüketici ──► Cloudflare (WAF + Access) ──tunnel──► 127.0.0.1:3080
DevOps       ──► Tailscale (ZTNA)          ──────────► SSH / Console :3091
Cihaz        ──► Egress 443 whitelist      ──────────► GHCR, HuggingFace, cloud API
```

## Kurulum sırası

| Sıra | Faz | Doküman bölümü |
|------|-----|----------------|
| 1 | OS + Docker + GPU | FRESH-INSTALL Faz 1–2 |
| 2 | IT egress onayı | FRESH-INSTALL Faz 3, IT-REQUEST |
| 3 | Tailscale (admin) | FRESH-INSTALL Faz 4 |
| 4 | /opt/babilus bootstrap | FRESH-INSTALL Faz 5 |
| 5 | Platform deploy | FRESH-INSTALL Faz 6 |
| 6 | Cloudflare Tunnel | FRESH-INSTALL Faz 7 |
| 6b | Cloudflared ingress `/metrics` ve FastAPI docs path'lerini bloklar | `deploy/networking/cloudflared/config.yml.example` |
| 7 | GitHub runner | FRESH-INSTALL Faz 8 |
| 8 | Host hardening | FRESH-INSTALL Faz 9 |
| 9 | Audit | `tools/diagnostics/audit-device-security.sh` |

**Kritik:** Tailscale (Faz 4) → hardening (Faz 9). SSH kilitlemeden önce Tailscale erişimini doğrula.

## Port binding

```yaml
ports:
  - "127.0.0.1:3080:3080"   # gateway
  - "127.0.0.1:3091:3091"   # Console ve /status
# Worker'lar: ports YOK
```

## Scriptler

| Script | Amaç |
|--------|------|
| `tools/diagnostics/audit-device-security.sh` | Güvenlik taraması |
| `deploy/networking/setup-tailscale.sh` | Admin ZTNA |
| `deploy/networking/setup-cloudflared.sh` | Public API tunnel |
| `deploy/install/harden-host.sh` | UFW + SSH |
| `deploy/install/install-base-system.sh` | Docker + NVIDIA (Faz 2) |

## İlgili dosyalar

- **`docs/deployment/fresh-install.md`** — sıfırdan kurulum (ana rehber)
- `docs/operations/it-request.md` — kurumsal IT talebi
- `deploy/networking/cloudflared/README.md` — tunnel detayı
- `deploy/networking/tailscale/README.md` — ACL detayı
