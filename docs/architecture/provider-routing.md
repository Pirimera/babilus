# Model yönlendirme ve sağlayıcı yönetimi

18 Aralık 2026 · [Rota çözümleyici](../../packages/babilus-runtime/src/routing_catalog.rs) · [API sözleşmesi](../../contracts/openapi.yaml)

## 1. Yapılandırma kaynakları

| Kaynak | Sorumluluk |
|---|---|
| [Sağlayıcılar](../../config/providers/registry.yaml) | Servis bağlantıları, anahtar değişkenleri, yetenekler ve her bulut modelinin desteklediği görevler |
| [Görev rotaları](../../config/models/routing.yaml) | Birincil hedef, isteğe bağlı yedek, görsel alt görevler ve süreler |
| [Model kayıtları](../../config/models/registry.yaml) | Yerel model kimlikleri, aileleri ve kurulum bilgileri |
| [Cihaz profilleri](../../config/devices/profiles.yaml) | Donanıma uygun varsayılanlar ve cihazın açık metin rotaları |
| Tenant politikası | Özellik ve bulut izinleri, görev düzeyinde seçimler, varsayılan metin modeli |

## 2. Metin rotasının önceliği

Her alan bağımsız çözülür. İlk mevcut seçim kullanılır.

1. Tenant politikasındaki `task_overrides.<görev>`.
2. Cihaz profilinin `text_routing` alanı.
3. Birincil hedef için tenant’ın `models.llm` seçimi. Sohbet isteğinin açıkça belirttiği model bu varsayılanı yalnız o çağrıda değiştirir.
4. Platform görev rotası. Yerel birincil hedef platformun varsayılan LLM’i ise cihazın LLM seçimi uygulanır. Ayrı seçilen bir görev modeli korunur.
5. Yapılandırılmış birincil hedef yoksa mevcut üretim seçimi ve ardından kayıtlı varsayılan.

Tenant’ın göndermediği `fallback` alanı alttaki seçimi devralır. Açık `fallback: null` yedeği kapatır. Platformun kısmi güncellemesinde de eksik alan korunur, açık `null` mevcut yedeği kaldırır.

## 3. Çalıştırma ve önizleme

`GET /v1/admin/routing/effective` ve çalıştırıcılar `resolve_effective_routing` kullanır. `provider_chain` içindeki her adım sağlayıcıyı, modeli, `slot` bilgisini ve anahtar durumunu taşır. İzin dışı bulut adımları elenir. Aynı etkin hedef ikinci kez denenmez. Metin çalıştırıcısı anahtarı eksik veya devre kesicisi açık bir hedefi atlar. İlk başarıda durur. JSON ve SSE sohbet yanıtları başarılı modelin adını taşır.

Senkron katalog ve etkin rota, `stream` alanıyla akış desteğini bildirir. Bu yetenek yalnız `chat_completions` için açıktır. Metin çağrılarında `timeout_ms`, görevdeki `max_ms`, tenant’ın `max_wait_seconds` değeri ve platformun `default_max_ms` değeri sırasıyla değerlendirilerek belirlenir. GPU sırası, devre kesici kontrolü, birincil çıkarım ve yedek aynı monoton süre sınırına tabidir. Yedeğe yalnız kalan süre verilir. İstemciye görünür metin gönderildikten sonra hedef değişmez.

Görsel analizde paralel alt görevler ve izinli yedekleri aynı bitiş zamanını kullanır. Süre dolduğunda tamamlanan alt görevlerin sonuçları korunur. Ses sentezi çağrısında geçit, rota bütçesi ve servis sınırından kısa olanı uygular.

`GET /v1/admin/providers` ile gelen `capabilities` ve `model_tasks` alanları yönetim ekranında seçilebilir bulut hedeflerini belirler. Sunucu, kayıt sırasında aynı kısıtları uygular. `POST /v1/admin/routing/validate` yazmadan önce `valid`, `errors` ve `warnings` döndürür. Politika eşitlemesi geçersiz rotayı HTTP 422 ile reddeder.

## 4. Implementasyon durumu

### Gateway

| Bileşen | Dosya | Durum |
|---------|-------|-------|
| Provider types & protocol | `packages/babilus-runtime/src/inference.rs` | ✅ |
| Local LLM provider | `packages/babilus-runtime/src/worker.rs` | ✅ |
| Cloud adapters | `packages/babilus-runtime/src/cloud.rs` | ✅ |
| Provider chain executor | `packages/babilus-runtime/src/inference.rs` | ✅ |
| Provider registry loader | `packages/babilus-runtime/src/config.rs` | ✅ |
| Unified config | `config/providers/registry.yaml` | ✅ |
| Effective routing | `packages/babilus-runtime/src/routing_catalog.rs` | ✅ |
| Vision provider chain | `packages/babilus-runtime/src/vision.rs` | ✅ |
| Job dispatch | `packages/babilus-runtime/src/dispatch.rs` | ✅ |
| Queue reliability | `packages/babilus-runtime/src/consumer.rs`, `job claim`, callback retry | ✅ |

### Admin API

| Endpoint | Durum |
|----------|-------|
| `GET /v1/admin/routing/catalog` | ✅ |
| `GET /v1/admin/routing/effective` | ✅ (provider_chain preview) |
| `GET /v1/admin/providers` | ✅ |
| `PUT /v1/admin/tenants/{id}/policy` | ✅ |
| `GET /v1/admin/usage` | ✅ (temel) |
| `POST /v1/admin/routing/validate` | ✅ |
| `GET /v1/admin/cloud/routes`, `PUT /v1/admin/cloud/routes/{route_id}` | ✅ [Deneme isteğiyle model değişimi](../../config/README.md#change-a-cloud-model) |
| `PUT /v1/admin/cloud/retirements` | ✅ [Elle girilen kapanış tarihi ve onaylı yedeğe geçiş](../../config/README.md#change-a-cloud-model) |
| `PUT /v1/admin/providers/{id}/credentials` | ⏳ backlog (key rotate via .env) |

### Ops Console

| Ekran | Durum |
|-------|-------|
| Dashboard, health, queue | ✅ |
| Routing matrisi (form editor) | ⏳ kısmi — API hazır, UI genişletme backlog |
| Provider key status | ✅ (read-only via admin API) |

### Tüketici admin UI

| Özellik | Durum |
|---------|-------|
| Platform tenants, policy sync | ✅ |
| Routing effective preview | ✅ |
| Providers list (read-only) | ✅ |
| Playground sync text | ✅ (consumer sync proxy) |
| Playground vision (async) | ✅ generic `submit_job` + poll |
| Task override matrisi (form) | ⏳ backlog |

---

## 5. Tüketici entegrasyon — generic job API

Playground ve admin artık özel action yerine generic job API kullanır:

| Tüketici | Babilus |
|-----|-------|
| Yönetim istemcisi, `submit_job` | `POST /v1/jobs/submit` |
| Yönetim istemcisi, `get_job` | `GET /v1/jobs/{id}` + ensure-enqueued |
| İstemci sunucu katmanı | submit/poll/recovery helpers |
| İstemci arayüzü | frontend submit+poll |

---

## 6. Kabul kriterleri

- [x] Effective routing API tenant + task için provider chain döner
- [x] Local → cloud chain sırası testlerle kanıtlandı (`test_providers.py`, `test_fallback.py`)
- [x] `cloud_fallback.enabled=false` iken cloud çağrılmaz
- [x] Provider key eksikse chain atlar; `key_status` admin API'de
- [x] Vision/jobs hardcoded worker URL yerine registry routing
- [x] Geçersiz politika yazımı HTTP 422 ile reddedilir
- [ ] Usage API task/provider kırılımı (backlog)

---

## 7. Backlog (Faz 3+)

- [ ] BYOK tenant provider credentials
- [x] Görsel etiketleme ve moderasyon için izinli bulut yedeği
- [ ] Cost budgets & alerts
- [ ] A/B routing (staging model % traffic)
- [ ] Ops-console routing form editor
- [ ] Tüketici task override matris UI
- [ ] Stuck `processing` job recovery (ops)

---

## 8. Yapılandırmayı kaydetme

[Rota, istem ve ses kataloglarının](../../config/README.md) GET yanıtı `revision` içerir. Bu değer okunan dosyanın SHA-256 özetidir. PUT, taslak açıldığında alınan değeri taşır. [Ortak yazıcı](../../packages/babilus-runtime/src/config_write.rs) dizin kilidi altında sürümü karşılaştırır, dosyayı tekrar okur ve değişiklikleri uygular. Aday YAML tekrar ayrıştırılıp doğrulanır. Yazıcı aynı dizinde hazırladığı dosyayı diske eşitler, sürümü yeniden denetler ve dosyayı atomik olarak değiştirir.

| Sonuç | Davranış |
|---|---|
| Başarı | Güncel belge ve yeni sürüm döner. Önbellek temizlenir ve diğer süreçlere bildirim gönderilir. |
| HTTP 400 veya 422 | Uygun olmayan hedef, geçersiz içerik ya da eksik sürüm reddedilir. |
| HTTP 409 | `CONFIG_REVISION_CONFLICT` ile taslak korunur. Kullanıcı güncel kaydı yükleyebilir. |
| HTTP 503 | `CONFIG_WRITE_UNAVAILABLE` ile dosyaya erişilemediği bildirilir. |

İstemlerin varsayılan ve yerelleştirilmiş katmanları tek dosyada değişir. [Eski kurulumlar için taşıma adımları](../deployment/README.md#upgrade-an-existing-prompt-catalog) dağıtımdan önce uygulanır.

## 9. Görev davranışları

- Özetleme, çeviri ve sohbet yerel modelle başlar. Yeniden yazma ve üretimin varsayılan tek hedefi vardır.
- `content_enrich` varsayılan olarak bulut birincili ve yerel yedek içerir. Bulut izni yoksa yalnız yerel yedek çalışır.
- Görselde `labels` ve `moderation` izin varsa buluta geçebilir. OCR ve yüz tanıma yerel kalır. Her alt görev kendi sırasını izler.
- Ses sentezi `local_tts` üzerinden `espeak-ng` kullanır. Yönetim ekranında motor sabittir, süre ayarlanabilir.
- Ollama ve vLLM seçilen modeli çalıştırır. Ollama adını geçit [model kaydından](../../config/README.md) okur ve istekle gönderir. Örneğin `qwen3-32b` için bu ad `qwen3:32b` olur. İsteğe bağlı vLLM sunucusundaki modelin kimliği `vllm:yayıncı/ad` biçimindedir ve istek başka motora gitmez. Eksik modelde izinli bir sonraki hedef denenir.
