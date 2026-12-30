# Kaynaklı özeti çevrimdışı inceleyin

Depo kökünde aşağıdaki komutlardan biriyle iki kurgusal duyuruyu açın. Bu örnekler yalnızca yerel JSON dosyası okur. GPU, sağlayıcı anahtarı ve çalışan bir Babilus kurulumu gerekmez.

```bash
python3 examples/python/read_example.py publishing.brief
node --experimental-strip-types examples/typescript/read-example.mts publishing.brief
```

İlk duyuruda açılış 8 Mayıs, düzeltmede 10 Mayıs. [Beklenen taslağı](../../capabilities/publishing/brief/examples/output.json) açın. Tarihin yalnızca düzeltmeye dayandığını gösteren `duzeltme@2` kimliğine dikkat edin. [İkinci vaka](../../capabilities/publishing/brief/eval/cases.jsonl) iki kaynak çeliştiğinde insan incelemesi bekler.

Aynı komutta `legal.clauses` kullanarak sözleşme girdisini görün. [Beklenen yanıtta](../../capabilities/legal/clauses/examples/output.json) deneme teslimi istisnasını kontrol edin. Örneklerin tamamı [paket dizininde](../../capabilities/README.md).

[English guide](README.en.md)

## Çevrimdışı demo

Linux veya WSL üzerinde AMD64 ya da ARM64 işlemci ve yönetici olmayan bir kullanıcı kullanın. Rust 1.100.1, Python 3.11, PostgreSQL sunucu araçları (`initdb`, `pg_ctl`, `pg_config`) ve `valkey-server` (veya `redis-server`) gerekir. Çalışan bir veritabanına, Docker'a, GPU'ya veya sağlayıcı anahtarına ihtiyaç yoktur. [Hazırlık aracı](../../tools/dev/sync-python.py) sabitlenmiş uv sürümünü bulamazsa pip ile geçici olarak kurar. İlk hazırlık paket indirebilir.

```bash
python3 tools/dev/sync-python.py tools --dev
cargo build --locked --workspace --release
```

Ardından depo kökünde tek komutla çalıştırın.

```bash
tools/.venv/bin/python -I tools/dev/demo.py
```

**Simülasyon.** İki yapay duyuruda sergi tarihi önce 8 Mayıs olarak verilir, sonra 10 Mayıs'a ertelenir. Demo aşağıdaki kontrollerden biri başarısız olursa hata koduyla çıkar.

1. Metin izni kapalıyken kurum kataloğu boş kalır, doğrudan istek HTTP 404 alır. Yalnızca yönetici önizlemesi `TASK_DISABLED` gerekçesini gösterir.
2. İzin açılınca [`evidence.quote` 1.0.0](../../docs/development/capability-api.md) “10 Mayıs” ifadesini yalnızca `notice@2` içinde bulur. Düzeltme çıkarıldığında `insufficient_evidence` döner. Her iki sonuç insan incelemesi gerektirir. Demo onay vermez ve yayın yapmaz.
3. Metin özeti ve kuyruktaki `content.enrich` işi aynı yapay girdiyi kullanır. Özetin başındaki **[DEMO • SABİT YANIT]** etiketi modelin benzetildiğini gösterir. İş `queued` durumundan `completed` durumuna geçer. Yerel alıcı sonucun imzasını denetler.

`--json` seçeneği aynı kontrolleri çalıştırıp `simulation: true` ve `model: "fixed-response"` içeren tek bir rapor döndürür. Bu akış model kalitesini veya hızını ölçmez. Deneysel alan paketlerini etkinleştirmez.

[Başlatıcı](../../tools/dev/demo.py) Rust geçidini ve tüketiciyi ayrı süreçlerde çalıştırır. Geçit yalnızca yerel bağlantı kabul eder. Sabit yanıt servisi ve imzalı sonucu alan uç, `127.0.0.1` üzerinde ortak bir geçici port kullanır. PostgreSQL ve Valkey özel bir dizinde Unix soketleriyle çalışır. Her çalıştırma yeni anahtarlar üretir. Geçit mevcut `.env`, `.job-keys.env`, kurum kayıtları ve uygulama bağlantılarını kullanmaz. Çıkışta geçici servisler kapatılır ve dizin silinir.

**Başlatma sorunu yaşarsanız** `pg_config --bindir` çıktısındaki dizinde `initdb` ve `pg_ctl` bulunduğunu ve `valkey-server` ya da `redis-server` komutunun çalıştığını kontrol edin. Farklı kurulumlarda `PG_BIN` ile PostgreSQL araç dizinini, `VALKEY_SERVER` ile Valkey veya Redis çalıştırılabilir dosyasını seçebilirsiniz. [Demo profili](../../deploy/profiles/demo.json) yalnızca bu komuta aittir. Üretim başlatıcısı profili reddeder.

## Paketleri doğrulama

Python 3.11 ve kilitli geliştirme ortamıyla çalıştırın.

```bash
python3 tools/dev/sync-python.py tools --dev
tools/.venv/bin/python -I tools/lib/capability_packs.py
tools/.venv/bin/python -m unittest tools.ci.test_capabilities -v
```

İlk komut geliştirme ortamını hazırlar. Sonraki iki komut çevrimdışı çalışır. Okuyucu her paketin kimliğini, sürümünü, dillerini ve SHA-256 özetini JSON dizisi olarak verir. Testler örneklerdeki kaynak sürümlerini, alan rehberlerini ve B04 envanteriyle tutarlılığı da kontrol eder.

Paketleri lisanslarıyla birlikte listelemek için `tools/.venv/bin/python -I tools/dev/pack_hub.py catalog` çalıştırın. [Çevrimdışı Hub kılavuzu](../../docs/capabilities/HUB.md) dış katkıyı almayı, iki inceleme kararını kaydetmeyi ve kurulan dosyaları doğrulamayı anlatır. Akışı sentetik örnekle sınamak için `tools/.venv/bin/python -m unittest tools.ci.test_pack_hub -v` çalıştırın.

Yalnızca iki paketi incelemek için dizinleri açıkça verin.

```bash
tools/.venv/bin/python -I tools/lib/capability_packs.py \
  capabilities/publishing/brief capabilities/legal/clauses
```

Aynı dizini iki kez verirseniz komut hata kodu 1 ile çıkar. Hata iletisi standart hata akışına yazılır. Standart çıktıda kısmi bir katalog oluşmaz. Bir dosya değiştiğinde [paket biçimini](../../docs/capabilities/PACK.md) ve sürümünü kontrol edip doğrulamayı yeniden çalıştırın.

Bu işlem sağlayıcı çağırmaz. Dilin doğruluğu, model kalitesi ve uzman onayı ayrıca değerlendirilir. Çevrimdışı komutlar geçit yapılandırmasını değiştirmez. `publishing.brief` 0.1.0 için [yerel API örneğini](../../docs/development/capability-api.md#kaynaklı-editoryal-özet) ve [editör puanlamasını](../../docs/development/capability-api.md#editör-değerlendirmesi) ayrıca deneyebilirsiniz.

## İlk istek

Demo geçici sunucusunu kapatır. Aşağıdaki eşdeğer istek ayrı bir geliştirme
geçidinde `capability.evidence.quote@1.0.0` izni olan kurum anahtarı kullanır.
Başarıda HTTP 200 ve her çağrıda farklı bir çalışma kimliği bekleyin.

```http
POST /v1/capabilities/evidence.quote/run HTTP/1.1
Authorization: Bearer <tenant-key>
Content-Type: application/json

{"version":"1.0.0","locale":"tr","input":{"quote":"10 Mayıs"},"sources":[{"ref":"notice@2","text":"Açılış 10 Mayıs."}]}
```

```json
{"run_id":"5c02f817-b385-4c12-a6ab-483522b46c45","capability_id":"evidence.quote","version":"1.0.0","locale":"tr","output":{"status":"matched","source_refs":["notice@2"]},"review_status":"required","decision":{"code":"EXACT_QUOTE_FOUND","execution":"local","external_actions":false}}
```

401 alırsanız kurum anahtarını, 404 için sürümü ve yetenek iznini,
422 için kaynak kimliğini ve boşluk içermeyen en az bir karakter olduğunu
kontrol edin. 429 için kotayı inceleyin. 503 için önce hazır olma durumuna
ve geçiş defterine bakın. Yetkiyi genişletmeden aynı örneği yeniden deneyin.

**Yerel ölçüm** · WSL Linux ARM64, Rust 1.100.1, Python 3.11, PostgreSQL 16, Valkey 7.
Boş sanal ortam ve sıcak paket önbelleğiyle tek denemede hazırlık 0,274 sn,
demo 3,135 sn sürdü. Araç kurulumu ve indirme hariçtir. Sabit yanıt kullanıldı.
[Gerçek yerel model denemesi](../../docs/development/capability-api.md#tek-kaynaktan-yerel-özet)
için süre ve kalite ölçülmedi.

## İnceleme ekranı

```bash
tools/.venv/bin/python -I tools/dev/review.py build/inceleme.html
```

Üretilen dosyayı tarayıcıda açın. Katalogdaki görevleri genişletin,
düzeltmenin hangi kaynağı değiştirdiğini ve yanlış istisnanın geri dönüş
önerisini inceleyin. Sayfa çevrimdışıdır. Sabit yanıtlı demo ve yapay
puanları birleştirir. Yönetici anahtarı istemez. Var olan dosyayı korumak
için her denemede farklı bir çıktı adı seçin.

## Bağımsız kurulum kaydı

Temiz kopyada ön koşulların kurulum süresini ayrıca not edin.
`python3 -I tools/dev/first_run.py` yeni geçici ortam ve sabit yanıtlı demo
sürelerini ayrı yazar. Komut çıktısı, `git rev-parse HEAD`, seçilen dil,
indirilen bağımlılıklar, takıldığınız adım ve çözümle birlikte özel inceleme
kaydına girer. Hata kaydından sırları çıkarın. İki ayrı kişinin denemesi
gerekir. [Katkı incelemesi](../../CONTRIBUTING.md#independent-first-runs-and-translation-review)
paket sürümünü, çeviriyi, istisnaları ve izinleri kapsar.
