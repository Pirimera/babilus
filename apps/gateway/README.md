# Rust servislerini yerel ortamda doğrulama

[HTTP süreci](src/main.rs) ve [iş tüketicisi](../job-consumer/src/main.rs) ayrı çalıştırılabilir dosyalar üretir. İkisi de [ortak yürütme kütüphanesini](../../packages/babilus-runtime/src/lib.rs) kullanır. [Kök Cargo dosyası](../../Cargo.toml) tüm Rust paketlerini birleştirir. Komutları depo kökünden çalıştırın.

Yeni sürümlerde iki rol de Rust kullanır. Model servisleri ve eğitim Python’da kalır. Mevcut bir kurulum için [geçiş ve geri dönüş adımlarını](../../docs/deployment/README.md#rust-control-plane) izleyin.

## Tekrarlanabilir kontroller

Depo kökünde [deney ortamını](../../tests/README.md) hazırlayın. Docker kontrolleri için yerel Docker Engine, Compose, Buildx ve OpenSSL gerekir. Aşağıdaki komutlar yerel mimaride çalışır. İmaj ve zafiyet veritabanı indirmeleri ağ erişimi gerektirir.

```bash
bash tests/verify.sh
python3 -m unittest tools.lib.test_release tools.lib.test_rust_compose tools.lib.test_gpu_sample
docker buildx build --load -f apps/gateway/Dockerfile --target gateway -t babilus-rust:gateway-test .
docker buildx build --load -f apps/gateway/Dockerfile --target consumer -t babilus-rust:consumer-test .
bash tools/ci/check-images.sh babilus-rust:gateway-test babilus-rust:consumer-test
bash tools/ci/scan-images.sh rust babilus-rust:gateway-test babilus-rust:consumer-test
```

- [Servis testi](../../tests/e2e/check_service.py) geçici PostgreSQL 16 ve Valkey soketleri, ayrı HTTP işçileri ve imza doğrulayan yerel alıcı kullanır. Sentetik GB10 profili kilit ve yönlendirme kurallarını çalıştırır. Fiziksel model çağrısı yapılmaz.
- [İmaj deneyi](../../tools/ci/check-images.sh) geçici bir iç ağda iki ayrı süreç çalıştırır. Port yayımlamaz. Tek kullanımlık anahtarlar ve katalog kopyaları kullanır. İmajlar UID 1000 ile, salt okunur kök dosya sisteminde ve ek yetkiler olmadan başlar.
- [Tarama](../../tools/ci/scan-images.sh) kilit dosyası ve iki imaj çıktısını ayrı denetler. [İmaj kontrolleri](../../.github/workflows/rust-images.yml) AMD64 ve ARM64 için bağımsız doğrulama yapar. Normal kod denetimi imaj yayımlamaz. [Release](../../.github/workflows/release.yml) iki mimari için taranmış imajları yayımlar.
- [Compose testi](../../tools/lib/test_rust_compose.py) üretim yapılandırmasında iki rolün imajını, başlangıç komutunu, yetki sınırlarını ve sağlık denetimini doğrular. Bu aşama konteyner başlatmaz.

### ARM64 üzerinde AMD64 denetimi

[AMD64 betiği](../../tools/ci/check-amd64.sh) Linux ARM64 üzerinde üç ikili dosyanın hedef mimarisini denetler. Rust testlerini, PostgreSQL sahiplik testini ve on bir pilotu QEMU ile çalıştırır. Sistem genelinde ikili biçimi kaydetmez. Gerçek AMD64 imajı ve performans için yerel AMD64 çalıştırıcısı gerekir.

Deney bağımlılıklarına ek olarak `x86_64-unknown-linux-gnu` Rust hedefini, x86-64 için GCC, binutils ve glibc kök dizinini, `readelf` ve QEMU kullanıcı kipi araçlarını hazırlayın. GB10'da QEMU 10.2.1 ile doğrulandı. Farklı dizinler için `QEMU_X86_64` ve `QEMU_X86_64_SYSROOT` kullanın. Önce kilitli bağımlılıkları hazırlayın, ardından depo kökünden normal kullanıcıyla çalıştırın.

```bash
(cargo fetch --locked --target x86_64-unknown-linux-gnu)
bash tools/ci/check-amd64.sh
```

## Çalışma kipleri

Çıplak ikili dosyalarda varsayılan `isolated` kipi yalnızca `/tmp/babilus-chat-*` altındaki deneme depolarıyla çalışır. İmajlar açıkça `BABILUS_RUNTIME=service` seçer. Bu kip `BABILUS_TEST_*` değişkenlerini reddeder. Gerçek PostgreSQL ve Valkey adreslerini kullanabildiği için denemelerde yalnız geçici depoları bağlayın. Tüketici açılışta süresi dolan işleri uzlaştırır ve bekleyen teslimatları gönderebilir.

| Ayar | Davranış |
|---|---|
| `DATABASE_URL`, `VALKEY_URL` | Özel Compose ağı veya Unix soketleri. PostgreSQL TCP bağlantısında kullanıcı, veritabanı ve en az 16 bayt parola gerekir. Bu sürüm PostgreSQL için TLS sağlamaz. `sslmode=require` ile açılmaz. |
| `PLATFORM_ADMIN_KEY`, `OPS_REQUIRE_TAILSCALE` | Yönetici anahtarı en az 16 bayt olmalı. Kimlik gerektiren kurulumda başlıkları yalnız güvenilir ters vekil sağlamalı. Ölçüm uçları da bu denetimi kullanır. |
| `JOB_SECRET_KEYS`, `JOB_SECRET_ACTIVE_VERSION` | Etkin sürüm ve saklanan başvuru, geri çağrı ve teslimatların kullandığı sürümler doğrulanır. Mevcut veride önceki anahtarları koruyun. Bu kontrol sürüm adlarının varlığını doğrular. İmzalı deneme, anahtar içeriğini de sınar. |
| `BABILUS_CONFIG_DIR`, `DEVICE_PROFILE` | Mutlak katalog dizini ve açık cihaz profili gerekir. Üretim düzeninde katalog güncellemelerini geçit yapar. Tüketici salt okunur bağlar. |
| `*_SERVICE_URL`, `OLLAMA_URL` | [Sekiz işçi adresi ve vektör servisi](../../packages/babilus-runtime/src/runtime.rs) bağımsız ayarlanır. Adresler kimlik bilgisi, sorgu veya yol içermeyen HTTP ya da HTTPS kökleri olmalı. |
| `LOCAL_TEXT_TRANSPORT`, `LLM_ENGINE`, `VLLM_SERVER_URL` | Yerel metin varsayılan olarak `worker` ile `llm-service` üzerinden gider. `direct` seçilirse geçit ve tüketici motoru doğrudan çağırır. `VLLM_SERVER_URL` tek vLLM adresidir. İki süreçte aynı değerler gerekir. [Geçiş ve geri dönüş](../../docs/operations/runbook.md#local-text-transport) |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `DEEPSEEK_API_KEY`, `ZAI_API_KEY`, `META_API_KEY`, `MOONSHOT_API_KEY` | İsteğe bağlı servis anahtarları. Her biri tek bir sabit HTTPS köküne bağlı. Anahtar varsa [katalog](../../config/providers/registry.yaml) adresi veya değişken adı farklıysa açılış durur. Anahtar değişiminden sonra iki süreç yeniden başlatılır. |
| `PROVIDER_CIRCUIT_ENABLED`, `PROVIDER_CIRCUIT_FAILURE_THRESHOLD`, `PROVIDER_CIRCUIT_WINDOW_SECONDS`, `PROVIDER_CIRCUIT_OPEN_SECONDS` | Varsayılan olarak 60 saniyede 5 hata ilgili hedefi 120 saniye devre dışı bırakır. Her model ayrı izlenir. Kapanan bir bulut modeli aynı sağlayıcının diğer modellerini etkilemez. |
| `SSRF_ALLOWED_HOSTS` | Özel ağa erişmesi gereken medya veya teslimat hedeflerinin tam adları. Genel özel ağ izni uygulanmaz. DNS sonuçları her bağlantı için sınanır ve sabitlenir. Medya yönlendirmelerinin her adımı ayrıca denetlenir. İmzalı POST yönlendirme izlemez. |
| `CONSOLE_ORIGIN`, `CONSOLE_SECRET_KEYS`, `CONSOLE_SECRET_ACTIVE_VERSION`, `CONSOLE_BIND_HOST`, `CONSOLE_BIND_PORT` | `CONSOLE_ORIGIN` boşsa konsol dinleyicisi kapalıdır. Doluysa tarayıcının gönderdiği tam adresleri virgülle listeler. HTTPS ya da yerel `http` adresi gerekir. Anahtar TOTP sırlarını şifreler ve iş anahtarlarından farklı olmalıdır. Varsayılan adres `127.0.0.1:3082`. |
| `BABILUS_BIND_HOST` ve `BABILUS_BIND_PORT` | Geçit varsayılan olarak `127.0.0.1:3080` kullanır. İmaj dinleyicisi konteyner ağına açılır. Ana makinedeki portu Compose sınırlar. |
| `JOB_METRICS_HOST` ve `JOB_METRICS_PORT` | Tüketici varsayılan olarak `127.0.0.1:3081` kullanır. Konteynerde yalnız iç ağdaki sağlık, hazırlık ve yönetici ölçüm uçlarını sunar. |

`babilus-gateway --check` ve `babilus-consumer --check` açılış doğrulamalarını yapıp çıkar. İş almaz, port açmaz ve veritabanına migration uygulamaz. [Derleme](../../packages/babilus-runtime/build.rs) 001–019 dosyalarının adlarını ve SHA-256 özetlerini ikiliye ekler. Sürüm, ad veya özet farkı açılışı durdurur.

`babilus-gateway console-setup KULLANICI` konsol için 24 saat geçerli, tek kullanımlık bir kurulum anahtarı yazdırır. Yeni kullanıcı yönetici olur. Var olan kullanıcının rolü korunur, parolası ve TOTP sırrı sıfırlanır.

`babilus-health gateway` ve `babilus-health consumer` süreç sağlığını denetler. Ek `--ready` parametresi `ready=true` arar. Bakımda süreç sağlıklı kalabilir. Hazırlık kontrolü modelin yanıt verdiğini kanıtlamaz. `babilus-gateway --probe` ayrıca GPU kilidini alarak yerel LLM işçisine tek bir sentetik istek gönderir. Yanıtta Ollama motoru, başarılı durum ve dolu çıktı gerekir. Deneme yanıtı reddedilir.

## Bulut ve medya doğrulaması

[Bulut istemcisi](../../packages/babilus-runtime/src/cloud.rs) kimlik bilgilerini ve hedefi gönderimden önce tekrar eşleştirir. HTTP yönlendirmesi ve ortamdan devralınan vekil sunucular kapalıdır. Katalog anahtarı denetiminde `configured` yalnızca yerel yapılandırmayı gösterir. Gerçek hesap bakiyesini ve model erişimini göstermez.

Metin ve sohbet için `cloud_fallback.enabled` ile `allow_text` birlikte açık olmalıdır. Akışta ilk görünür metinden sonra hedef değişmez. İlk içerik öncesindeki hata ve kalan süre, izinli yedek rotayı belirler. Kullanım kesinleşmeden Valkey sonucu yayımlanmaz. Önbellek isabeti yeni bulut tokenı yazmaz. İş tekrarlarında ölçülmüş tokenlar tek çalışma kaydında toplanır.

Görselde `enabled` ve `allow_vision` birlikte gerekir. Yalnız Google etiketleme ve moderasyon adımları doğrulanmış görsel baytlarını alabilir. Belge, yüz ve OCR verisi yerelde kalır. Başarılı görsel analiz bir istek sayar. Sağlayıcının görsel tokenları günlük bulut toplamına eklenmez.

[AVIF denetimi](../../packages/babilus-runtime/src/vision/media/avif.rs) özgün dosyanın kapsayıcısını, süre ve kare tablolarını, AV1 başlıklarını tarar. Piksel çözme işçide kalır. 32 MiB, toplam 50 milyon piksel ve 10.000 kare üst sınırları uygulanır. Eksik dosyalar ve doğrulanamayan düzenler reddedilir. [Ayrıştırıcı kaynağı](../../packages/babilus-runtime/THIRD_PARTY.md) imajda `/usr/share/doc/babilus/THIRD_PARTY.md` dosyasında da belirtilir.

## Gözlem ve devir sınırı

Yayın aracı, `BABILUS_HEALTH_WORKERS` değerini dağıtım profilindeki servislerden üretir. Etkinleştirilmeyen işçiler yoklanmaz. Etkin bir işçi erişilemezse `down` olarak görünür. Bu ayar görev yönlendirmesini değiştirmez. Eşzamanlı sağlık sorguları sürmekte olan makine ölçümünü paylaşır.

İsteğe bağlı [yerel kayıt okuyucusu](../../docs/operations/service-logs.md) için `HOST_LOG_RELAY_DIR` değeri `HOST_ROOT_PATH` altındaki dizini belirtir. Docker yönetim soketi gateway'e bağlanmaz. Kayıt okuyucusu tanımlanmadığında geçmiş ve canlı akış kapalı kalır.

[İşletim kılavuzundaki](../../docs/operations/runbook.md#collect-process-metrics) sayaçları rol ve süreç bazında toplayın. İş tüketicisinde `babilus_job_queue_wait_ms`, `babilus_job_processing_ms` ve `babilus_delivery_attempt_ms` histogramları ile `babilus_callback_deliveries_total` sayacı bulunur. Tek HTTP denemesinin süresi, yeniden denemeler dahil toplam teslimat süresinden farklıdır.

[Salt okunur SQL](../../deploy/diagnostics/job-latency.sql) son 24 saatteki başarıların kuyruk, işlem ve toplam teslimat p95 değerlerini, örnek sayılarını ve tüm bekleyenler içindeki en eski kaydın yaşını döndürür. Örnek yoksa yüzdelik değer boştur. İş satırı son çalışmanın zamanlarını, teslimat satırı her çalışmanın ayrı sonucunu taşır. Gerçek karşılaştırmada her rolü eşdeğer yükle ayrı ölçün.

Bulut rotaları yerel HTTP sunucularıyla sınandı. Gerçek sağlayıcı uçlarıyla deneme yapılmadı. Ana makine ölçümleri bağlı dizinlere dayanır. Ayrılmış bellek için eksiksiz DRM sayaçları veya güncel [NVIDIA örneği](../../docs/operations/gpu-telemetry.md) gerekir. GB10 gibi paylaşımlı bellek kullanan bir cihazda kullanım yüzdesi varken ayrılmış bellek boş kalabilir. Gerçek cihaz ve alıcı, iki mimaride yayımlanmış tam servis kümesi, geri dönüş ve yedi günlük temsili ölçüm doğrulanana kadar [Rust geçişi](../../docs/deployment/README.md#rust-control-plane) açık kalır.
