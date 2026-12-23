# Hangi sürüm hangi rolü çalıştırıyor?

**Yeni sürümlerde geçit ve iş tüketicisi Rust kullanır.** Kurulu cihazın durumunu envanterden doğrulayın. Depodaki değişiklik çalışan kurulumu güncellemez.

## Rol matrisi

[Normal sürüm](../../tools/lib/release.py) `prod`, `inference` ve `gpu` katmanlarını, `core` ve `inference` profillerini seçer. Yerel mimari CI denemesi GPU katmanını atlar. Her iki planda da 12 zorunlu servis bulunur. Başvuru sürümünde 15 imaj rolü vardır. Bunların 11’i zorunlu servislere aittir. Ollama ayrıca [çıkarım katmanında](../../deploy/compose/inference.yaml) sabitlenir.

| Rol | Çalışma ortamı | İmaj ve kanıt |
|---|---|---|
| `gateway` | Rust | `GATEWAY_IMAGE`, [gateway hedefi](../../apps/gateway/Dockerfile) |
| `job-consumer` | Rust | `JOB_CONSUMER_IMAGE`, aynı dosyada consumer hedefi |
| `postgres`, `valkey` | PostgreSQL 19, Valkey 8.1 | `POSTGRES_IMAGE`, `VALKEY_IMAGE`. [Ortak tarifler](../../deploy/images/) ve [geçiş provası](../operations/runbook.md#postgresql-and-valkey-image-upgrades) |
| `ops-console` | Nginx | `OPS_CONSOLE_IMAGE`, [arayüz imajı](../../apps/ops-console/Dockerfile) |
| `llm`, `vlm`, `face`, `ocr`, `transform`, `video` | Python | [Worker kaydı](../../workers/worker-images.yaml) ve rol başına imaj özeti |
| `ollama` | Yerel model sunucusu | Sunucu imajı, kurulu model ağırlıklarının sürümünü göstermez. |
| `vllm-vlm` | vLLM | İsteğe bağlı. [Kurulum profilinde](../../deploy/profiles/README.md) `"vision_engine": "vllm"` ile seçilir. İmaj [katmanda](../../deploy/compose/vision-vllm.yaml) sabitlenir. |
| `console` | Nginx | İsteğe bağlı. Profilde `"web_console_port"` ile seçilir. `CONSOLE_IMAGE`, [konsol imajı](../../apps/console/Dockerfile) |
| `tts` | Python, işlemcide eSpeak NG | İsteğe bağlı. Profilde `"speech": true` ile seçilir. |
| `image-gen`, `training` | İsteğe bağlı | Sürümde yer alır. Üretim motoru veya eğitim adımı bulunmadığı için başlatılmaz. |

Eski Python manifestleri envanterde okunabilir. [Geçiş ve geri dönüş](README.md#rust-control-plane) için uyumlu paket ve özgün iş anahtarları gerekir.

## Envanter komutu

[Envanter aracı](../../tools/diagnostics/release_inventory.py) Python 3.11 ve üzeriyle depoda ve kurulu pakette çalışır. İlk komut tabloyu, ikincisi tam imaj özetlerini içeren JSON çıktısını verir.

```bash
python3 -I tools/diagnostics/release_inventory.py --table
python3 -I tools/diagnostics/release_inventory.py --release /path/to/release.env
tools/.venv/bin/python -I tools/diagnostics/release_inventory.py --profile deploy/profiles/cpu-remote.json --table
```

- Profil belirtilmezse DGX Spark GB10 planı kullanılır. Üçüncü komut PyYAML içeren geçit ortamında [CPU örneğini](../../deploy/profiles/README.md) okur. Tüm rolleri listeler. Yalnızca geçit, tüketici, PostgreSQL, Valkey ve seçilmişse yönetim konsolu zorunludur. `cpu-cloud` ve [`cpu-remote`](README.md#cpu-remote) başlatılabilir. İkinci profil için özel model kaydı ve TLS doğrulaması gerekir.
- Araç önce kurulu paketin `.release-source` kaydını, yoksa Git revizyonunu kullanır. Kaynak bilinmiyorsa `source_commit` boş kalır. Bilinen kaynak ile manifest çelişirse işlem durur.
- Yol verilmezse paket kökündeki `release.env` okunur. Dosya yoksa `repository_defaults` yalnızca depodaki planı gösterir. Eski bir manifestte her iki veri servisi de eksikse `legacy_manifest` görünür. Eksik özetler tahmin edilmez. Yeni sürüm doğrulaması iki özeti de zorunlu tutar.
- Varsayılan çalışma Docker, PostgreSQL veya GPU erişimi istemez. `null`, `unknown` ve `not_observed` kanıt eksikliğini belirtir. Manifestin üretim tarihi kaydedilmemişse dosya zamanından tarih çıkarılmaz.

Yalnızca yetkili bir yerel incelemede kurulumun gerçek Compose proje adını verin. Başlatıcının varsayılan proje adı `deploy`. Kurulumda `COMPOSE_PROJECT` ile farklı bir ad seçtiyseniz örnekte o adı kullanın. Çıktıyı kurum içinde tutun. Komut kurulum başlatmaz ve sürüm onayı vermez.

```bash
python3 -I tools/diagnostics/release_inventory.py --observe deploy
```

Araç yerel Unix soketi üzerinden seçilen projenin servislerini inceler. Tek seferlik Compose görevlerini dışarıda bırakır. Varsa NVIDIA modeli ve sürücüsü ile işlemci mimarisini kaydeder. Tek bir çalışan PostgreSQL konteynerinin imajı manifestle eşleştiğinde ve kaynak revizyonu bilindiğinde salt okunur bir işlemle geçiş sırasını, dosya adlarını ve özetlerini karşılaştırır. İş içeriği, bağlantı dizeleri, tüm ortam değişkenleri ve günlükler alınmaz.

| Durum | Yorum |
|---|---|
| `image_match` | Konteynerin imaj referansı beklenen özetle aynı. Revizyon etiketi bulunmayabilir. Bu sonuç sağlık, çıkarım veya trafik kanıtı sağlamaz. |
| `image_mismatch`, `revision_mismatch` | İmaj veya kaynak revizyonu farklı. Aşamalı geçişi ve seçilen manifesti inceleyin. |
| `no_reference` | Servis gözlendi, karşılaştırılacak sabit imaj yok. |
| `absent`, `not_running`, `multiple` | Servis bulunamadı, durdu veya birden fazla örnek bulundu. İsteğe bağlı rollerin yokluğu beklenebilir. |

JSON içindeki `observed_at` yerel gözlem zamanıdır. Başarılı çıkış raporun üretildiğini gösterir. Yayın kararı için [sürüm denetimleri](README.md#deploy-flow) geçerlidir.

## CI ve güncelleme listesi

| Kanıt | Sonuç ve açık kontrol |
|---|---|
| Her sürüm | [Release](../../.github/workflows/release.yml) için tüm OCI indekslerini iki mimaride tara, yayın özetini karşılaştır, iki yerel mimari başlangıcını ve yedekten dönüşü doğrula. |
| Bağımlılık değişiklikleri | [Teknoloji kararlarına](../decisions/technology-stack.md) göre eylem commit’lerini, temel imaj özetlerini, Trivy veritabanı tarihini, Python ve Rust kilitlerini incele. Model ağırlığı ve sürücü değişikliklerini gerçek donanımda ayrıca değerlendir. |
