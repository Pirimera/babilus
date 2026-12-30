# Rust geçidi ve iş tüketicisi için izole doğrulama

[Rust geçişi](../docs/deployment/README.md#rust-control-plane) iki Rust sürecini aynı sözleşmeyle sınar. `babilus-gateway` tüm [OpenAPI işlemlerini](../contracts/openapi.yaml) sunar. `babilus-consumer` PostgreSQL'de kayıtlı işleri sahiplenir, yürütür ve imzalı teslimatları yeniden dener. İki kopya aynı Rust ikililerini kullanır. Birinde sıfırdan şema 019 kurulur, diğerinde [010 örneğine](fixtures/schema_010.sql) numaralı geçişler uygulanır. Testler HTTP sözleşmesini, beklenen yan etkileri ve iki kurulumun eşdeğerliğini denetler. Aynı kodda iki kurulumu da etkileyen hatalar için bağımsız beklentiler gerekir.

## Dizinler

| Dizin | Kapsam |
| --- | --- |
| [contract](contract/) | HTTP sözleşmesi ve işlem kimlikleri |
| [parity](parity/) | İki geçidin ortak karşılaştırma altyapısı ve davranışları |
| [integration](integration/) | PostgreSQL, Valkey ve katalog etkileşimleri |
| [e2e](e2e/) | Kabulden teslimata tam iş akışları ve geri dönüş |
| [performance](performance/) | Kapasite, çevrimdışı yük raporu ve isteğe bağlı cihaz deneyi |
| [fixtures](fixtures/) | Sentetik sağlayıcılar ve test girdileri |

Komutları depo kökünden çalıştırın. Tek bir senaryoyu çalıştırmak için hazırlık adımlarından sonra örneğin `tools/.venv/bin/python -m tests.contract.check_contract` kullanın. Gerçek cihaz deneyi otomatik testlere dahil değildir.

## Çalıştırma

Linux’ta normal kullanıcı hesabı, Rust 1.100.1, rustfmt ve Clippy, PostgreSQL 19, Valkey ve Python 3.11 araç ortamı gerekir. `PG_BIN`, `initdb` ile `pg_ctl` dizinini gösterir. Betikler önce `valkey-server`, yoksa `redis-server` arar. İkisi de kabuk yolunda değilse `VALKEY_SERVER` değerini çalıştırılabilir dosyanın tam yoluna ayarlayın. Geçici paketlerin ek kitaplıkları için `PILOT_LIB` yalnız depo süreçlerine uygulanır.

Depo kökünde [CI'ın](../.github/workflows/ci.yml) kullandığı komutları çalıştırın. Geliştirme ortamının konumunu değiştirdiyseniz `PILOT_PYTHON` değerine Python çalıştırıcısının tam yolunu verin.

```bash
python3 tools/dev/sync-python.py tools --dev
export PG_BIN="$(pg_config --bindir)"
bash tests/verify.sh
```

[Doğrulama betiği](verify.sh) Ruff, rustfmt, Clippy, Rust testleri ve kilitli sürüm derlemesinden sonra kısa sohbet ve kuyruk karşılaştırmalarını ve `check_*.py` dosyalarını çalıştırır. Özel veritabanı gerektiren testleri normal Cargo koşusu atlar. [Kilit testi](integration/check_leases.py) `private_lease_contract` testini, [kabul testi](contract/check_admission.py) ise [Rust HTTP testlerini](../packages/babilus-runtime/tests/admission.rs) geçici ortamlarda çalıştırır.

CI aynı denetimleri [parçalara](shards.py) böler. `verify.sh lint` ve `verify.sh build` Rust adımlarını, `verify.sh suites PARÇA DİZİN` senaryoların bir bölümünü çalıştırır. `verify.sh coverage DİZİN` her senaryonun tam bir kez geçtiğini ve ortak sözleşme kapsamını doğrular. Yeni `check_*.py` dosyaları kendiliğinden bir parçaya eklenir.

[Geçiş tablosu](contract/migration.md) eski Python testlerinin hangi davranışlarını nerede sınadığımızı gösterir. [Sözleşme denetimi](contract/client.py) işaretlenen HTTP çağrılarında yanıtı ve başarılı isteği OpenAPI ile doğrular. Betik işlem kimliği, durum kodu ve içerik türünü geçici dosyada toplar. Başarılı yanıt biçimi, korunan işlemde 401 veya gerekli ret senaryosu eksikse son adım hata verir. `promoteModel` kapalı olduğu için 409 beklenir. `getTenantPolicy` eşitlenmemiş tenant için de geçerli bir yanıt üretebildiğinden bu işleme hatalı girdi koşulu uygulanmaz. Eski istemcilere özgü bazı girdiler ayrıca sınanır ve belgelenmiş başarı sayımına katılmaz.

Tam sabit sağlayıcı ölçümü için ayrıca aşağıdaki komutu kullanın. Güncel uygulamanın sonuçlarını ayrı kaydedin.

```bash
tools/.venv/bin/python -m tests.parity.compare --full > /tmp/babilus-chat-fixed.json
```

Karşılaştırma betiği her kurulum için ayrı geçici PostgreSQL kümesi ve Valkey sunucusu başlatır. İkisi de yalnız geçici dizindeki Unix soketlerini dinler. Kataloglar geçici dizine kopyalanır. Gerçek ortam dosyaları, tenant ayarları ve sağlayıcı kimlik bilgileri alınmaz. Her çalıştırma yeni anahtarlarla deneme politikalarını kurar. İki geçit ve [sabit sağlayıcı](fixtures/fixture.py) yalnız `127.0.0.1` üzerinde geçici portlarda dinler. İstekler dış ağdan gelmez. Çıkışta geçici sunucular ve veriler kaldırılır.

[Gerçek cihaz deneyi](performance/device.py) ayrı bir komuttur. Önceden hazırlanmış izole yerel LLM worker, 32768–65535 aralığındaki bir portta `/infer/stream` sunmalıdır. Operasyonel servislerin portlarını kullanmayın. Sabit sağlayıcı ölçümü sona erdikten sonra portu `PILOT_PORT` değişkenine atayın.

```bash
tools/.venv/bin/python -m tests.performance.device --worker-port "$PILOT_PORT" --samples 30 --max-tokens 32
```

## İzole senaryolar

| Denetim | Kapsam |
|---|---|
| [İstek kabulü](contract/check_admission.py) | İki veritabanında da tenant uyuşmazlığı, bakım modu, bozuk sayaçlar, devre dışı özellikler, kota, seçenekler ve iş türleri için 186 ret senaryosu. İşçi çağrıları, kullanım, iş, teslimat, denetim ve kuyruk kayıtları denetlenir. |
| [API kaydı](contract/check_contract.py) | 104 yöntem ve yol için HTTP isteği, işlem kimlikleri, Bearer, yönetici kimliği, tenant hız sınırı ve `Retry-After` |
| [Çevrimdışı demo](e2e/check_demo.py) | Geçersiz uygulama ayarları altında Rust geçidiyle ret, düzeltilmiş kaynağın kaldırılması, etiketli sabit yanıt, gerçek kuyruk ve imzalı sonuç. İzin verilmeyen bağlantılar ağ isteği göndermeden sınanır. |
| [Yerel motorlar](parity/check_local_text.py) | Gerçek `llm-service` kodu ve doğrudan bağlantı, sentetik Ollama ve vLLM. Motor seçimi, gönderilen alanlar, JSON ve SSE yanıtları, bozuk veya eksik yanıt, süre sınırı, istemcinin ayrılması, yedek rota ve kuyruktaki zenginleştirme. Yalnız yeni kurulumda çalışır. |
| [Yetenek API’si](parity/check_capabilities.py) | Taslak ve kayıtlı politika kararı, veri sınıfı, katalog görünürlüğü, sürüm izni ve iptali, eşleşen kaynaklar, kota ve kullanım. Reddedilen istekte iş, sağlayıcı çağrısı veya kullanım kaydı oluşmaması |
| [Model karşılaştırması](parity/check_evaluate.py) | Model çağırmayan önizleme, onaysız modele hiçbir şey gönderilmemesi, aynı girdinin sabitlenen modele gitmesi, başka modelin yanıtının reddi, süre sınırı, canlı yönlendirme durumunun ve kurum kayıtlarının değişmemesi. Yanıtlar sentetiktir. |
| [Saklanan karşılaştırma](parity/check_evaluation_runs.py) | Sentetik setin sabit planı, seçilen sözlük sürümünün korunması, beklenen sonucun ve sözlüğün modele gitmemesi, terimlerin ayrı değerlendirilmesi, kişi işaretleri, aynı planın yeni raporu, iptal, kuyruktaki işe ve kurum isteğine öncelik, süreç ölümü ve planlı kapanıştan sonra devam, eksik sözlük, onayı kalkan model, yanıt vermeyen motor ve içeriksiz denetim kaydıyla silme. Yanıtlar sentetiktir. |
| [Kurum sözlüğü](parity/check_glossary.py) ve [sözlüklü işler](e2e/check_glossary_jobs.py) | Taslak, çelişki, yayımlama, etkin sürüm ve geri dönüş, terim içermeyen denetim kaydı, kurum ayrımı, sözlüğün modele gitmemesi, zorunlu sözlük yokken model çağrılmaması, kısmi rapor ve işin kabul edildiği sürümü koruması. Terimler ve yanıtlar sentetiktir. |
| [Yerel özet](parity/check_summary.py) | İzin iptali ve yeniden verilmesi, kaynak sürümü, bozuk önbellek, görev süresi, şema, kullanım ve CPU profilinde dış çağrı yapılmadan ret. Yerel işçi sentetiktir. |
| [Editoryal özet](parity/check_evidence.py) | Dört sentetik vaka, iki dilde kaynaklar, seçilen parçanın doğru kaynak sürümünden alınması, serbest iddia ve geçersiz seçimlerin reddi, önbelleksiz kullanım ve yetki iptali. [Puanlama testi](../tools/ci/test_capabilities.py) geçerli atıfla yanlış tarihi ayrıca sınar. |
| [Sohbet](parity/compare.py) ve [rota seçimi](parity/check_chat_routing.py) | JSON, SSE, varsayılan ve atanan model, süre sınırı, yetki engeli, iptal ve katalog değişimi |
| [Bulut metni](parity/check_cloud.py) ve [süre sınırı](parity/check_cloud_timeout.py) | Yedi sağlayıcıda istek başlıkları, gönderilen alanlar, JSON ve SSE yanıtları, izin iptali, önbellek, tokenlar ve kesilen akış. Rust için beş zaman aşımı, istemci iptali ve yerel yedeğe geçiş |
| [Bulut işleri](parity/check_cloud_jobs.py) ve [görsel yedeği](parity/check_cloud_vision.py) | Kilitli kullanım işleminde Valkey görünürlüğü, denemeler, imzalı teslimat, izin değişikliği, Google etiketleme ve moderasyon. AVIF dahil özgün baytların ve MIME türünün korunması |
| [Operasyon](integration/check_operations.py) ve [yönetim](parity/check_admin.py) | Bağımlılık kesintileri ve geri kazanım, bakım, ölçümler, CSV dışa aktarımı ve günlüklerde hassas alanlar |
| [Metin](parity/check_text.py), [vektör](parity/check_embeddings.py), [görüntü](parity/check_vision.py), [ses](parity/check_audio.py) | Dil, görev, yetki, yönlendirme, zaman bütçesi, bozuk sağlayıcı yanıtı, kısmi sonuç ve faturalandırma |
| [Yüz eşleşmesi](parity/check_vision.py), [kuyruk sonucu](e2e/check_consumer.py) ve [geçersiz eşleşme](e2e/check_failures.py) | Eşleşen yüzün `celebrity.id` değeri API yanıtında, PostgreSQL kaydında ve imzalı teslimatta korunur. Eşleşme nesnesinde kimlik eksikse dönüşüm başlamaz ve kullanım yazılmaz. |
| [Kayıtlar](integration/check_records.py), [politikalar](integration/check_tenants.py), [platform](integration/check_platform.py), [kataloglar](integration/check_catalogs.py), [ses kataloğu](integration/check_voice_catalog.py), [günlükler](integration/check_logs.py) | Eşzamanlı yazımlar, anahtar değişimi, denetim kaydı, yapılandırma yenileme ve özel Unix soketi üzerinde SSE |
| [Model kataloğu](integration/check_model_catalog.py) | Yedi sağlayıcının model listesi, sayfalama, yeni ve listeden kalkan modeller, hatada son listenin korunması, eşzamanlı yenileme ve yetkisiz istekte dış çağrı yapılmaması. Listelenen model kayıt olmadan yönlendirmeye giremez. |
| [Bulut rotaları](integration/check_cloud_routes.py) | Sentetik sağlayıcılarla model değişimi. Deneme isteği, reddedilen model, geri dönüş, yeni sürümü izleme, kapanış tarihi, onaylı yedeğe geçiş, elle girilen tarih, cihaz rotası ve bulut izni olmayan tenant. |
| [Yerel model kataloğu](integration/check_hub.py) | Sentetik Hugging Face ve motorla donanım uyumu, biçim, lisans onayı, disk ve bellek reddi, favoriler, tek indirme, iptal ve beklenmeyen dosya özeti. İsteğe bağlı vLLM sunucusunda onaylı hesap, tam paket indirme, bellek boşaltma, başlatma ve durdurma. Reddedilen istekte motora çağrı gitmez. |
| [vLLM yöneticisi](integration/check_vllm_server.py) | Sentetik model deposu ve motorla sürdürülen indirme, dosya özeti, yönlendirme reddi, deneme isteği, metin dışı içerik reddi, çökme ve kapanış. Gerçek model veya GPU kullanmaz. |
| [Depo geçişi](../tools/ci/check-images.sh) | Redis 7.4 ile yazılmış sentetik verinin Valkey imajında açılması, kuyruk, bakım bayrağı, birim ve özgün dosyanın korunması. Docker gerektirir. |
| [İşler](integration/check_jobs.py) ve [sahiplik](integration/check_leases.py) | Aynı anahtarlı yarış, 409, tenant sınırı, iptal, süresi dolan sahiplik ve sonuçla aynı işlemde kullanım ve teslimat |
| [Tüketici](e2e/check_consumer.py) ve [hatalar](e2e/check_failures.py) | İki Rust geçidinden Rust tüketicisine altı etkin tür, iki kapalı tür, izin kaybı, eksik kuyruk indeksi, süreç ölümü, kurtarma, işçi hatası ve geçersiz yanıt için farklı ret kodları |
| [B02 iş tanılama](e2e/check_job_diagnostics.py) | Hazır olma, örnek işin HTTP sonucu, 503 sonrası imzalı teslimat, bozuk girdi ve izin kaybı kodlarının iş durumu, teslimat ve günlükte eşleşmesi ve [özel sayaçlar](../docs/operations/runbook.md#diagnose-job-failures) |
| [Uygulama erişimi](e2e/check_app_access.py) | Aynı kurumdaki ikinci uygulama ve başka kurum için iş sınırı, idempotency tekrarı, görev izninin yalnız daralması, anahtar yenilemede kuyruktaki iş, iptal edilen anahtar, denetim kaydı ve kayıtlarda anahtar ya da metin bulunmaması |
| [MCP erişimi](parity/check_mcp.py) | İki veritabanı geçmişinde çalışma alanı ve uygulama izinleri, iki yönün ayrılığı, oturumda izin ve anahtar iptali, katalog görünürlüğü ve dış araç çağrısı yapmadan keşif. |
| [İnceleme ajanı](parity/check_agent.py) | Çalışma alanı ve uygulama izinleri, bir ve iki adımlık sınırlar, izin iptali, erken durma, kullanım ve içerik içermeyen kayıtlar. Model yanıtları sentetiktir. |
| [Uygulama iş akışı](parity/check_workflow.py) | Kaynaklı özetten Son Okuma'ya aktarım, uygulama ve kurum izinleri, iki adım arasında anahtar iptali, kota, sözlük, yarım rapor ve metin içermeyen denetim kayıtları. Model yanıtları sentetiktir. |
| [Girdi ret nedenleri](e2e/check_rejections.py) | Video, 403, 404, bozuk ve büyük dosya, piksel sınırı, izinsiz yönlendirme. Kodun iş yanıtında, imzalı teslimatta ve günlükte aynı olması, adresin hiçbirine yazılmaması, 503 için yeniden deneme |
| [Teslimat](integration/check_delivery.py) ve [yeniden başlatma](e2e/check_rollback.py) | İmzalı gövde, 503 sonrası tekrar, iki tüketici, süresi dolan teslimat hakkı, tüketici yeniden başladığında bekleyen imzalı teslimatı tamamlama |
| [GPU sahipliği](integration/check_gpu.py) | Tek ve çok cihaz eşlemesi, kilit yenileme, önceki sahip, bağlantı kopması, PostgreSQL kaybı ve Valkey kaydının değişimi |
| [Servis kipi](e2e/check_service.py) | Ayrı işçi adresleri, şema ve anahtar hataları, sekiz gün bekleyen iş, imzalı teslimat, ölçümler, bakım ve kapanış |
| [İşçi kapasitesi](performance/check_capacity.py) | Yönetim API’si ile çalışan tüketicide sınırı 1 → 2 → 1 değiştirme, süre sınırı, iptal ve kullanım |
| [Uzun kuyruk](e2e/check_backlog.py) | Valkey bildirimleri eksik 49 ve 25 saatlik sentetik işler, bekleyen teslimat, tek işçi ile ilerleme ve [SQL yüzdelikleri](../deploy/diagnostics/job-latency.sql) |
| [Trafik raporu](performance/check_workload.py) | Yedi günlük kesintisiz örnekler, eksik zaman dilimi, sayaç düşüşü, süreç yenilenmesi ve boş veri denetimleri |

## Yerel motor kaydı

[Denetim](parity/check_local_text.py) genel API isteğini, motorlara giden istekleri ve sonucu [kayıtla](fixtures/local_text.json) karşılaştırır. [Sentetik motorlar](fixtures/engines.py) gerçek model çalıştırmaz. Kayıtta worker’a ait bilgi yoktur. Aynı kayıt, worker olmadan çalışan [doğrudan bağlantıyı](../docs/architecture/local-text-engines.md) da sınar. Bilinçli farklar betikteki durumun `direct` alanında yazılıdır. `--transport` yalnız bir yolu çalıştırır.

Bilinçli bir davranış değişikliğinden sonra kaydı yenileyin ve farkı inceleyin. Görünür metin, kullanım ve bağlantının kapanması betikte ayrıca beklenir, bu yüzden yenileme bu hataları gizlemez.

```bash
tools/.venv/bin/python -m tests.parity.check_local_text --record
```

## Kuyruk karşılaştırması

[İş deneyi](parity/compare_jobs.py) iki şema kurulumunda Rust geçidini ve tüketicisini birlikte çalıştırır. Her çalışma kendi geçici depolarını, bir tüketici yuvasını ve imzayı denetleyen yerel alıcıyı kullanır. Sabit işçi `content.enrich` yanıtı döndürür. Her işte bir çıkarım, bir kullanım kaydı ve tek imzalı teslimat aranır. Beş ısınma işi ölçüm dışında kalır.

```bash
tools/.venv/bin/python -m tests.parity.compare_jobs --full
```

Kısa deneme düzen başına altı iş çalıştırır. Tam koşu başlama sırasını döndürerek üç turda her düzen için tur başına 120 iş gönderir. Hedef aralık 25 ms'dir. Rapor en büyük gönderim gecikmesini de içerir. Kuyruk, işlem ve teslimat süreleri PostgreSQL'in kendi zaman damgalarından ayrı hesaplanır. Rapor her tur için p95 verir. İşlerin zamanlaması, imza, yerel HTTP ve veritabanı dahildir. Gerçek model, dış ağ ve TLS maliyetleri kapsam dışıdır.

Güncel deneme iki farklı kurulum yolunu sınar.

## Sohbet karşılaştırması

- [Geçit](../packages/babilus-runtime/src/lib.rs) Bearer değerini SHA-256 ile özetleyip güncel [PostgreSQL politikası](../packages/babilus-runtime/src/admission.rs) üzerinden tenant’ı belirler. Hız sınırı, bakım, görev izni ve kota denetlenir. En fazla iki hedef seçilir. Sabit performans ölçümü yalnız yerel işçiyi kullanır.
- [Çıkarım](../packages/babilus-runtime/src/inference.rs) worker’a `/infer` veya `/infer/stream` üzerinden gider. İlk görünür metne kadar yedek rota aynı zaman bütçesini kullanabilir. Sonrasında kopuk akış hata olayıyla kapanır. Akışın sahibi HTTP yanıtıdır. İstemci bağlantısı kesilince worker bağlantısı bırakılır.
- [Filtre](../packages/babilus-runtime/src/filter.rs) bölünmüş işaretleri birleştirir ve gizli model muhakemesini ayıklar. Eşitlik testlerinde parçalanmış UTF-8, gizli önek, geçersiz sonuç, değişen model, yavaş okuyucu, ilk içerik öncesi ve sonrası kesinti sınanır.
- İki geçidin çıkışları kimlik ve oluşturulma zamanı çıkarılarak karşılaştırılır. Sonucun yanında model, işlem sırası, tokenlar, worker çağrıları, kullanım kaydı ve iptal davranışı denetlenir. Hatalı koşu başarısız çıkış koduyla durur.
- Her geçit aynı CPU’ya sabitlenir. PostgreSQL havuzunun üst sınırı 10, worker adresi başına boşta tutulan HTTP bağlantısı sınırı 20, tenant başına dakika ve gün sınırı 100.000’dir. Her iki geçit için TCP_NODELAY açıktır. Tüm yük aynı anda en fazla 16 bağlantı kullanır.

## Ölçümün sınırları

Sabit sağlayıcı görünür ilk metni, hata ve iptal sonuçlarını deterministik üretir. Ölçüm planı her geçitte 40 ısınma isteği sonrasında tur başına 1.000 başarılı istek içerir. Bunun %80’i akış, %20’si JSON’dur. Kısa ve uzun sentetik Türkçe, İngilizce ve Arapça girdiler dönüşümlüdür. Her eşzamanlılık düzeyinde üç tur yapılır, başlama sırası değiştirilir. Hata, kota, kesinti ve yavaş okuyucu örnekleri zamanlanan turların dışında ayrıca denenir.

İlk görünür içerik süresi için rol mesajı ve boş metin sayılmaz. `outside_worker_ms` her isteğin kendi zaman çizelgesinde worker’a varana kadar ve worker yanıtından istemci bitişine kadar geçen sürelerin toplamıdır. İstemci, yerel HTTP taşıması ve veritabanı bu ölçüme dahildir. Saf geçit içi süre ayrı ölçülmediğinden 20 ms karar eşiğine bu değeri uygulamayın. CPU süresi ve tepe yerleşik bellek yalnız geçit sürecine aittir. `release_ms` istemci iptalinden sağlayıcının bağlantı kapanışını görmesine kadar geçen süredir.

Rust doğrudan tek PostgreSQL sorgusuyla kimlik ve politikayı okur. Rust’ın kullanım yazımı aynı süreçte aynı tenant’a ait eşzamanlı tamamlamaları [FIFO sırasına](../packages/babilus-runtime/src/writers.rs) alır. Her kullanım kendi PostgreSQL işleminde kalır. Aynı anda izlenen farklı tenant sayısı 1.024 ile sınırlıdır. Sınır aşıldığında yeni tenant için doğrudan PostgreSQL satır kilidi kullanılır.

F3 deneyi tek sohbet ucuna aitti. Güncel izole sürümün ölçüm ve yönetim uçları bu tarihsel sonuçlara dahil değildir. Yerel deneme tek model sınıfı, CPU profili ve UTC gün sınırı kullanır. Sabit sağlayıcı CPU üzerinde çalışır. Cihaz testinde worker GPU’ya erişse de iki geçit aynı dev-local profiliyle denendiği için geçit düzeyinde paylaşılan GPU kilidi sınanmaz. Çoklu cihaz yükü, bulut rotaları ve gerçek trafik ayrı kanıt gerektirir.

## Güvenlik ve sınırlar

Varsayılan `isolated` kipinde Rust yalnız `/tmp/babilus-chat-*` altındaki özel depoları kabul eder. Bu kipte tüketici yönetici anahtarı kullanmaz. Docker günlükleri tek kullanımlık bir soketle sınanır. Deneme alıcısının adresi `receiver.invalid` ile sınırlıdır. Medya yalnız yerel işçiden indirilir.

[Servis testi](e2e/check_service.py) iki süreci de `BABILUS_RUNTIME=service` ile başlatır. Ana makinenin ortam değişkenlerini aktarmadan geçici dizine yeni depolar kurar. Yönetici anahtarı, iş anahtarları, alıcı ve işçiler deneme için üretilir. Bu kipte dış bağlantılar mümkün olduğundan özel adres istisnası testte yalnız `127.0.0.1` için verilir. İmzalı POST yönlendirme izlemez.

Bulut senaryolarında [ortam hazırlığı](parity/environment.py) yedi adresi geçici katalog kopyasında ayrı yerel yollara çevirir. Rust geçidi ve tüketicisi yalnız izole kipte `BABILUS_TEST_CLOUD_PORT` değerini kabul eder ve test anahtarlarını kendileri oluşturur. Sağlayıcı kimliği, ücret ve dış servisin erişilebilirliği bu testle doğrulanamaz.

Fiziksel GPU, gerçek bulut sağlayıcıları, gerçek alıcı ve yedi günlük temsili iş yüküyle devir provası ayrıca doğrulanmalıdır. [Rust geçişi](../docs/deployment/README.md#rust-control-plane) yerel kontrollerle canlı kabul koşullarını ayırır.

### Yetenek ve veri izinleri

`bash tests/verify.sh` aşağıdaki yerel karşılaştırmaları da çalıştırır.

- [Özetler](parity/check_summary.py) kayıt, zaman aşımı, revizyon ve önbelleği denetler.
- [Kanıt paketleri](parity/check_evidence.py) iki alanın sentetik kaynaklarını sınar.
- [Kuyruk](e2e/check_capability_jobs.py) iptal, yeniden teslim ve eşzamanlı olay tekrarını denetler.
- [Profil seçimi](parity/check_profiles.py) ikinci modelin onayını, durdurmayı ve koşullu geri dönüşü sınar.
- [Dışa aktarım](integration/check_feedback_export.py) geçici depoda iki kurumu ayırır.

Eski şemadan yükseltme ve teslimat saklama denetimleri ayrıca
[Python geçiş testlerindedir](../tools/database/test_schema_migrations.py).
