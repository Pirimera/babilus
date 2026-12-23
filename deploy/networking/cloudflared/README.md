# Cloudflare Tunnel — Public API

Outbound-only public erişim için `cloudflared` kurulumu.

## Dosya konumları (önemli)

| Konum | Repoda? | Açıklama |
|-------|---------|----------|
| `deploy/networking/cloudflared/config.yml.example` | Evet | Generic şablon — commit edilir |
| `deploy/networking/cloudflared/README.md` | Evet | Bu rehber |
| `babilus/cloudflared/` (repo clone kökü) | **Hayır** | Oluşturmayın — `.gitignore` ile engellenir |
| `/opt/babilus/cloudflared/config.yml` | Hayır | Cihazda gerçek tunnel config |
| `/opt/babilus/cloudflared/credentials.json` | Hayır | `chmod 600`, asla git'e girmesin |

Tunnel config **yalnızca** deploy hedefinde (`BABILUS_ROOT`, varsayılan `/opt/babilus`) yaşar.
Kaynak kod clone'unda `cloudflared/` klasörü tutulmaz.

Kurulum: `deploy/install/bootstrap.sh` veya `deploy/networking/setup-cloudflared.sh` şablonu cihaza kopyalar.

## Mimari

```
Tüketici / istemci → Cloudflare Edge (WAF + Access SSO)
                      ↓ tunnel (outbound from device)
                cloudflared → http://127.0.0.1:3080
```

## Exposure model

Tunnel'ın public hostname üzerinden **açtığı** ve **asla açmaması gereken** yüzeyler:

| Yüzey | Public? | Koruma |
|-------|---------|--------|
| `/v1/*` (consumer API) | Evet | Tenant API key (Bearer) |
| `/v1/admin/*` | Evet — tüketici tenant policy'yi tunnel üzerinden admin key ile senkronize eder | `PLATFORM_ADMIN_KEY` (Bearer) |
| `/health`, `/ready` | Evet | Yok (bilinçli; sadece durum döner) |
| `/metrics` | **Hayır** — ingress'te 404 | Gateway tarafında da admin auth ister (defense in depth) |
| `/docs`, `/redoc`, `/openapi.json` | **Hayır** — ingress'te 404 | — |

`config.yml.example` içindeki path kuralı `/metrics` ve FastAPI docs path'lerini
edge'de 404'lar; gateway ayrıca `/metrics` için admin auth zorunlu kılar.

**Önerilen ek kapı:** `/v1/admin/*` tek bir statik anahtarla korunuyor. Zero Trust
dashboard'da `/v1/admin/*` için **Cloudflare Access service-token policy** tanımla
(bkz. bölüm 5) — anahtar sızsa bile Access token'ı olmayan istemci admin API'ye ulaşamaz.

Not: `OPS_REQUIRE_TAILSCALE` yalnızca bir request header'ı kontrol eder; tunnel
üzerinden gelen trafikte bu header spoof edilebilir. Gerçek koruma admin key + Access'tir.

## Önkoşullar

- Cloudflare hesabı + Zero Trust lisansı
- Domain Cloudflare'de yönetiliyor (ör. `example.com`)
- Gateway `127.0.0.1:3080`'de dinliyor
- IT egress whitelist: `*.cloudflare.com`, `*.argotunnel.com`

## Kurulum

```bash
sudo ./deploy/networking/setup-cloudflared.sh
```

### 1. Tunnel oluştur

```bash
cloudflared tunnel login
cloudflared tunnel create babilus
# Tunnel ID ve credentials.json yolunu not al
```

### 2. DNS route

```bash
cloudflared tunnel route dns babilus babilus-api.example.com
```

### 3. Config

Şablon repoda: `deploy/networking/cloudflared/config.yml.example`. Cihaza kopyala ve düzenle:

```bash
sudo cp deploy/networking/cloudflared/config.yml.example /opt/babilus/cloudflared/config.yml
sudo chmod 600 /opt/babilus/cloudflared/config.yml
# <TUNNEL_ID> ve hostname değerlerini güncelle
```

`/opt/babilus/cloudflared/config.yml`:

```yaml
tunnel: <TUNNEL_UUID>
credentials-file: /opt/babilus/cloudflared/credentials.json

ingress:
  # /metrics ve FastAPI docs asla public olmasın (bkz. Exposure model)
  - hostname: babilus-api.example.com
    path: ^/(metrics|docs|redoc|openapi\.json)($|/)
    service: http_status:404
  - hostname: babilus-api.example.com
    service: http://127.0.0.1:3080
    originRequest:
      connectTimeout: 30s
      noTLSVerify: false
  - service: http_status:404
```

Credentials dosyası: `chmod 600`, root sahipliği.

### 4. Systemd

```bash
sudo cp deploy/systemd/cloudflared.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cloudflared
sudo systemctl status cloudflared
```

### 5. Cloudflare Access (Zero Trust)

Dashboard → Access → Applications → Add:

| Alan | Değer |
|------|-------|
| Type | Self-hosted |
| Domain | `babilus-api.example.com` |
| Policy | SSO (Google/Okta) + MFA |
| Service Auth | Service token for tüketici M2M |

Tüketici edge functions için **Service Token** oluştur; `CF-Access-Client-Id` + `CF-Access-Client-Secret` header'ları tüketici tarafında tutulur.

### 6. WAF

- Rate limit: 100 req/min per IP (ayarlanabilir)
- Bot fight mode
- Geo block (opsiyonel)

## Doğrulama

```bash
# Lokal
curl http://127.0.0.1:3080/health

# Tunnel üzerinden (Access token ile)
curl https://babilus-api.example.com/health \
  -H "CF-Access-Client-Id: ..." \
  -H "CF-Access-Client-Secret: ..."
```

## Staging

Staging için ayrı hostname:

```yaml
ingress:
  - hostname: babilus-api-staging.example.com
    service: http://127.0.0.1:3081   # staging gateway
  - hostname: babilus-api.example.com
    service: http://127.0.0.1:3080
  - service: http_status:404
```

## Sorun giderme

```bash
sudo journalctl -u cloudflared -f
cloudflared tunnel info babilus
```

| Sorun | Çözüm |
|-------|-------|
| Tunnel bağlanmıyor | Egress whitelist, credentials path |
| 502 Bad Gateway | Gateway down — `curl localhost:3080/health` |
| Access denied | Service token veya SSO policy |
