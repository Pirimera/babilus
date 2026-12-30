# Yetenek API’siyle alıntı denetimi ve yerel özetler

**Sürüm koşulu.** 014 veya sonraki şema gerekir. Güncel imajlar 019 ister. 010'dan yükseltirken
[011–014 geçişlerini birlikte uygulayın](../deployment/README.md#schema-014-compatibility-rehearsal).
Tek bir yeteneğin iznini açmak veya kaldırmak ek şema değişikliği gerektirmez.

Bir editörün “10 Mayıs” ifadesinin hangi duyuruda geçtiğini görmek istediğini düşünün. `evidence.quote` sürüm `1.0.0`, istekteki metinlerde ifadeyi birebir arar ve eşleşen kaynak sürümlerini giriş sırasıyla döndürür. Büyük küçük harf, boşluk ve Unicode karakter farkları sonucu değiştirir. Eşleşme, duyurunun gerçekliğini veya tarihin hâlâ geçerli olduğunu kanıtlamaz. Her sonuç insan incelemesi gerektirir.

Bu eşzamanlı işlem Rust geçidinde CPU ile çalışır. Model, ağdan kaynak okuma, araç, önbellek, iş kuyruğu veya callback kullanmaz. İkinci yerleşik yetenek [tek kaynaktan özet](#tek-kaynaktan-yerel-özet) üretir ve ayrı izin gerektirir. [Kaynaklı editoryal özet](#kaynaklı-editoryal-özet) ayrı bir sürüm izniyle çalışır. Aynı yöntemle sözleşme maddeleri çıkarılabilir. [Metin içi tutarlılık denetimi](#metin-içi-tutarlılık-denetimi) tek bir belgedeki çelişkileri konumuyla gösterir. Diğer dört alan paketi çevrimdışı kalır.

## Erişim ve geri alma

Platform yöneticisi, kurumun mevcut tam politikasını koruyarak `features` nesnesine `"capability.evidence.quote@1.0.0": true` ekler ve `PUT /v1/admin/tenants/{tenant_id}/policy` ile eşitler. Bu alan tek başına PUT gövdesi olarak kullanılmaz. İzin sürüme özeldir. Eksik izin, `false`, metin biçiminde `"true"` veya `features` içindeki `text` ya da `capability.run` anahtarlarından birinin `false` olması yeteneği gizler. `capability.run` bütün yetenekler için kapatma anahtarıdır. Tek başına çalıştırma izni vermez.

Geri almak için aynı politikada bu izni kaldırın veya `false` yapıp tekrar eşitleyin. Kurum anahtarıyla kataloğu ve doğrudan sürüm sorgusunu yeniden deneyin. Katalogdan kaldırılan sürüme yapılan geçerli istekler 404 döner. Veritabanı geçişi gerekmez.

**Önceki geçit sürümüne dönüş.** B05, `capability.run` anahtarını ve veri sınıfı alanını tanımaz. B07’de yalnızca genel kapatma anahtarıyla engellediğiniz sürümlerin açık izinlerini de geçişten önce kaldırın. Her iki geçitte de katalog ve doğrudan çalıştırma yanıtını tekrar denetleyin.

## Yönetici önizlemesi

Örneğin bir yönetici, `demo` kurumuna bu sürümü açmadan önce önerilen değişikliğin etkisini inceleyebilir. Aşağıdaki komutları özel yönetim ortamında, test geçidinin `BABILUS_URL` adresi ve ayrı `ADMIN_TOKEN` anahtarıyla çalıştırın. İlk istek yalnızca taslağı değerlendirir. İkincisi kurumun PostgreSQL’de kayıtlı politikasını okur. İki istek de politika kaydetmez, kullanım kotası ayırmaz, sağlayıcı çağırmaz veya iş oluşturmaz.

```bash
task='capability.evidence.quote@1.0.0'
curl -fsS -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' \
  "$BABILUS_URL/v1/admin/routing/validate?task=$task" --data-binary @- <<'JSON'
{
  "tenant_id": "demo",
  "features": {"capability.evidence.quote@1.0.0": true},
  "capability_data_classes": {"capability.evidence.quote@1.0.0": "internal"}
}
JSON
curl -fsS -H "Authorization: Bearer $ADMIN_TOKEN" \
  "$BABILUS_URL/v1/admin/routing/effective?tenant_id=demo&task=$task"
```

Taslakta `capability_decision.allowed` değeri `true`, yürütme yeri `local` olur. Kayıtlı politikada izin yoksa ikinci istek `GRANT_REQUIRED` döndürür. Kurum hiç eşitlenmemişse HTTP 404 ile `TENANT_NOT_SYNCED` gelir. Örnek gövdeyi tam kurum politikasının yerine yazmayın.

`validate` yanıtındaki `valid` yönlendirme yapılandırmasının geçerliliğini bildirir. Çalıştırma izni için ayrıca `capability_decision` alanını okuyun. `task` seçicisi yinelenirse, sürüm eksikse veya seçiciyle birlikte desteklenmeyen bir sorgu alanı gönderilirse HTTP 422 döner. Seçicisiz politika doğrulamasının yanıtı değişmez.

| Yöneticiye dönen `reason` | Anlamı |
| --- | --- |
| `TENANT_DISABLED` | Kurum kapalı. |
| `UNKNOWN_CAPABILITY` | Geçitte bu sürüm çalışmıyor. Yalnızca çevrimdışı kullanılan paketler de bu kapsamdadır. |
| `TASK_DISABLED` | Metin işleme veya yetenek çalıştırma kapalı. |
| `GRANT_REQUIRED` | Bu sürüme açıkça izin verilmemiş. |
| `ALLOWED` | Politika yerel çalıştırmaya izin veriyor. Kimlik doğrulama, bakım ve kota kontrolleri çalıştırma anında uygulanır. |

Veri sınıfını yalnızca yönetici, tam sürüm anahtarıyla `capability_data_classes` içinde tanımlar. `public`, `internal` ve `restricted` tanınır. Sınıf belirtilmemişse veya tanınmıyorsa karar `unknown` kullanır. İstemcinin gönderdiği metin bu sınıfı değiştiremez. `run` isteğine sınıf ya da önizleme kararı eklemek reddedilir.

Bu sürümde `external_allowed` her zaman `false` değerindedir. `external_reason` erişim reddinde `POLICY_DENIED`, yerel izinle birlikte sınıf bilinmiyorsa `UNKNOWN_DATA_CLASS`, diğer izinli durumlarda `LOCAL_ONLY` olur. Bulut izni bu sınırı kaldırmaz. Önizleme sonraki çağrılara hak vermez. Keşif ve çalıştırma her istekte güncel politikayı denetler. B05 istemcilerinin istek biçimi değişmez.

## Keşif ve çalıştırma

`BABILUS_URL` test geçidinin temel adresi, `TENANT_TOKEN` kurumun servis anahtarıdır. Yönetici anahtarını uygulamaya vermeyin. Geçit kurumu kimlik doğrulamadan belirler. Sorguda yalnızca isteğe bağlı `tenant_id` desteklenir. Gövdede veya sorguda belirtilen kurum doğrulanmış kimlikle uyuşmalıdır.

```bash
api="$BABILUS_URL/v1/capabilities"
auth="Authorization: Bearer $TENANT_TOKEN"
curl -fsS -H "$auth" "$api"
curl -fsS -H "$auth" "$api/evidence.quote/versions/1.0.0"
curl -fsS -H "$auth" -H 'Content-Type: application/json' \
  "$api/evidence.quote/run" --data-binary @- <<'JSON'
{
  "version": "1.0.0",
  "locale": "tr",
  "input": {"quote": "10 Mayıs"},
  "sources": [
    {"ref": "notice@1", "text": "Açılış 9 Mayıs."},
    {"ref": "notice@2", "text": "Açılış 10 Mayıs."}
  ]
}
JSON
```

İlk çağrı izinli sürümleri listeler. Hiç izin yoksa `{"capabilities":[]}` döner. İkinci çağrı girdi, kaynak ve çıktı şemalarını, sınırlamaları ve çalıştırılabilir bir örneği verir. Bu iki çağrı günlük çalışma kotasını tüketmez.

Son çağrının `output` alanı `{"status":"matched","source_refs":["notice@2"]}` olur. Karar kodu `EXACT_QUOTE_FOUND` değerini alır. Alıntıyı “11 Mayıs” olarak değiştirirseniz HTTP 200 ile `insufficient_evidence`, boş kaynak listesi ve `NO_EXACT_QUOTE` döner. İki durumda da `review_status` değeri `required` olur. Uygulama sonucu incelemeye sunar. Geçit bir onay veya dış işlem başlatmaz.

- Dil `tr` veya `en` olabilir. Alıntı en çok 512, kaynak başına metin en çok 4.096 karakterdir. Bir ile sekiz arasında kaynak gönderin.
- Her `ref` istek içinde tekil ve en çok 96 karakter olmalıdır. `notice@2` örneğindeki sürüm pozitif bir tam sayıdır. Kaynağın sürümünü ve metne erişim yetkisini çağıran uygulama doğrular.
- Başarılı her çalıştırma, eşleşme bulunmasa da bir günlük istek hakkı kullanır. GPU süresi ve bulut belirteci tüketmez. Tekrar gönderim yeni bir `run_id` üretir. Bu kimlikle kalıcı sonuç sorgulama veya istek tekilleştirme desteklenmez.

## Tek kaynaktan yerel özet

`text.summarize` sürüm `1.0.0` bir metni yerel modelle özetler. Yönetici mevcut kurum politikasında `features` içine `"capability.text.summarize@1.0.0": true` ekleyip tam politikayı eşitler. `text`, `text_summarize` veya `capability.run` kapalıysa sürüm katalogdan gizlenir ve çağrı reddedilir. [Yönetici önizlemesinde](#yönetici-önizlemesi) aynı tam anahtarı `task` olarak kullanın. İzin kararı modelin çalışır durumda olduğunu garanti etmez.

Çalışan bir yerel LLM işçisi ve bu sürüme erişebilen kurum anahtarıyla aşağıdaki örneği deneyin. Girdi olarak tek kaynak, `tr` veya `en` ve boş bir `input` nesnesi gönderin. Kaynak metni en çok 4.096 karakter olabilir.

```bash
curl -fsS -H "Authorization: Bearer $TENANT_TOKEN" \
  -H 'Content-Type: application/json' \
  "$BABILUS_URL/v1/capabilities/text.summarize/run" -d '{
    "version": "1.0.0",
    "locale": "tr",
    "sources": [{"ref": "notice@2", "text": "Sergi açılışı 10 Mayıs gününe ertelendi."}],
    "input": {}
  }'
```

Örnek bir `output` değeri aşağıdaki gibidir. Metin modele göre değişir.

```json
{"status":"draft","summary":"Sergi 10 Mayıs’ta açılacak.","source_refs":["notice@2"]}
```

Geçit `LOCAL_SUMMARY` kararını verir ve kaynak sürümünü istekten ekler. **Kaynak kimliği, modelin her iddiasını doğrulamaz.** Kaynak yetersizse model `{"status":"insufficient_evidence"}` döndürebilir. Geçit bu durumda HTTP 200, `INSUFFICIENT_EVIDENCE` ve boş `source_refs` döndürür. Her iki sonuç için `review_status` değeri `required` olur. Model onay veremez, atıf seçemez veya işlem başlatamaz.

- **Rota** mevcut `text_summarize` planının izinli hedeflerinden cihaz profilinde seçilen ve kayıt defterinde `llm` olarak tanımlanan yerel modelle sınırlıdır. Birincil veya yedek bulut hedefi, uzak özel model ve CPU profilindeki dış rota kullanılamaz. İstek model, süre, istem veya önbellek seçeneği kabul etmez.
- **Süre** mevcut metin rotasının bütçesinden gelir. Önbellek araması, yerel çıkarım ve çıktı denetimi aynı süreyi paylaşır. Modelden yalnızca `summary` alanı bulunan bir JSON nesnesi veya kanıt yetersizliği yanıtı kabul edilir. Boş, 4.096 karakteri aşan, yinelenen anahtar veya ek alan taşıyan çıktı reddedilir.
- **Yeniden kullanım** için yöneticinin tam sürüm anahtarını `capability_data_classes` içinde `public` olarak sınıflandırması gerekir. Diğer sınıflarda sonuç önbelleği okunmaz ve yazılmaz. Her başarılı çağrı, önbellek isabetinde de yeni bir `run_id` üretir ve bir günlük istek hakkı tüketir. Politika yeniden kaydedildiğinde eski sonuçlar kullanılamaz.
- **Geri alma** için sürüm iznini kaldırıp tam politikayı yeniden eşitleyin. İşlem sırasında yetki değişirse geçit sonucu döndürmez. Veritabanı geçişi gerekmez. Önceki sürümün önbellek anahtarları farklıdır. Eski bir geçide dönmeden önce o sürümün yetki ve önbellek davranışını inceleyin.

[Özet şeması](../../contracts/schemas/text-summarize.v1.json) · [İki geçidi karşılaştıran test](../../tests/parity/check_summary.py)

## Kaynaklı editoryal özet

Bir duyuru 8 Mayıs diyor. Düzeltme açılışı 10 Mayıs’a alıyor. `publishing.brief` sürüm `0.1.0` her iddia için kaynak ve sürüm isteyen bir taslak üretir. Editör, modelin hangi metni dayanak gösterdiğini ve düzeltmeyi dikkate alıp almadığını kontrol eder.

Yönetici kurumun tam politikasında `features` içine `"capability.publishing.brief@0.1.0": true` ekleyip politikayı eşitler. Önceden verilmiş bu izni yükseltmeden önce kontrol edin. `text`, `text_generate` ve `capability.run` açık olmalıdır. Model, cihaz profilindeki izinli yerel LLM ile sınırlıdır. Uygun yerel hedef yoksa HTTP 503 döner. Bulut yedeği, sonuç önbelleği, kuyruk, araç ve yayın işlemi kullanılmaz.

```bash
curl -fsS -H "Authorization: Bearer $TENANT_TOKEN" \
  -H 'Content-Type: application/json' \
  "$BABILUS_URL/v1/capabilities/publishing.brief/run" --data-binary @- <<'JSON'
{
  "version": "0.1.0",
  "locale": "tr",
  "input": {},
  "sources": [
    {"ref": "duyuru@1", "text": "Atölye 8 Mayıs'ta açılacak."},
    {"ref": "duzeltme@2", "text": "Önceki duyurudaki tarih değişti. Atölye 10 Mayıs'ta açılacak."}
  ]
}
JSON
```

`tr` ve `en` desteklenir. Her çağrıda 1–8 kaynak gönderin. Her kaynakta `ref` en çok 96, `text` en çok 4.096 karakterdir. Yinelenen veya sürümsüz kaynak HTTP 422 ile reddedilir. Kaynak erişimini ve metnin verilen sürüme ait olduğunu gönderen uygulama denetler. Geçit harici bir belge sistemine bağlanmaz.

Model, kaynakları belge sınırları korunarak numaralanmış metin parçaları halinde görür. En fazla sekiz parça seçer. Geçit her parçayı ve o parçanın sürümlü kaynak kimliğini aynı girdiden alır. İddialar kaynak sırasını ve özgün dili korur. `locale` inceleme notunun dilini belirler. Bir kaynak 32 parçayı aşarsa sonradan gelen bir düzeltmenin kaybolmaması için tek parça olarak sunulur.

Örneğin üst düzey `review_status` alanı `required` olarak kalırken `output` aşağıdaki gibi olabilir.

```json
{"status":"draft","items":[{"claim":"Atölye 10 Mayıs'ta açılacak.","evidence":["duzeltme@2"]}],"missing":[]}
```

| `output.status` | `decision.code` | Beklenen içerik |
| --- | --- | --- |
| `draft` | `EVIDENCE_DRAFT` | En az bir iddia, boş `missing` |
| `review_required` | `REVIEW_REQUIRED` | Çelişen ifadeler kendi kaynaklarıyla ayrı maddelerde gösterilir. Geçit `missing` alanına inceleme notunu ekler. |
| `insufficient_evidence` | `INSUFFICIENT_EVIDENCE` | Boş `items` ve en az bir eksik dayanak |

Her iddianın `evidence` listesinde tek bir tam kaynak kimliği bulunur. Model yanıtında serbest iddia metni, geçersiz veya tekrarlanan parça numarası ya da kararla uyuşmayan bir seçim varsa geçit yanıtın tamamını HTTP 502 `SCHEMA_VALIDATION_FAILED` ile reddeder. Kısmi taslak dönmez, günlük istek sayısı artmaz. Geçerli üç durumun her biri bir günlük istek hakkı tüketir. Geri almak için sürüm iznini kaldırın, tam politikayı eşitleyin ve katalogdan kalktığını doğrulayın. Veri geçişi gerekmez.

### Editör değerlendirmesi

**Kaynakta geçen bir bilgi güncelliğini yitirmiş olabilir.** Örneğin 8 Mayıs tarihi yalnızca `duyuru@1` içinde yer alır. Model düzeltmeyi gözden kaçırıp bu eski cümleyi seçebilir. Editör [kaynağı ve beklenen anlamı](../../capabilities/publishing/brief/eval/cases.jsonl) [ölçütlere](../../capabilities/publishing/brief/eval/rubric.md) göre karşılaştırır. Eski tarihi güncel gösteren bir iddia için `superseded_fact` seçer.

[Çevrimdışı ortamı](../../examples/quickstart/README.md) hazırladıktan sonra depo kökünde yalnızca sentetik vaka kullanın. Aşağıdaki örnek, hazır beklenen çıktıyla formun nasıl çalıştığını gösterir. Model değerlendirmesinde aynı vakanın kaynaklarını modele gönderin ve aday yanıtın yalnızca `output` nesnesini ayrı dosyaya kaydedin. Beklenen yanıtı modele vermeyin.

```bash
py=tools/.venv/bin/python
candidate=capabilities/publishing/brief/examples/output.json
form=$(mktemp)
"$py" -m tools.diagnostics.score_brief PUB-01 "$candidate" > "$form"
echo "$form"
```

Dosyadaki `claims` anahtarları 1’den başlayan madde numaralarıdır. Her birine `supported`, `unsupported_claim`, `invented_quote`, `wrong_source_version` veya `superseded_fact` yazın. `status_correct` ve `missing_correct` için ayrı ayrı `true` veya `false` girin. İddiasız bir yanıtta da bu iki değerlendirme zorunludur. Ardından aynı kabukta puanlayın.

```bash
"$py" -m tools.diagnostics.score_brief PUB-01 "$candidate" --review "$form"
```

Herhangi bir kritik hata veya yanlış durum ya da eksik dayanak değerlendirmesi `blocked: true` ve çıkış kodu 1 üretir. Eksik, farklı vaka, paket veya çıktıya ait formlar kod 2 ile reddedilir. Kod 0 yalnızca bu vakanın girilen puanlarıyla geçtiğini gösterir. Araç editör kimliğini doğrulamaz, onay vermez ve yayın yapmaz. Gerçek model ve uzman kabulü ayrıca ölçülür.

[İki geçidi karşılaştıran test](../../tests/parity/check_evidence.py) · [Paket sürümünü doğrulama](../capabilities/PACK.md)

## Uygulama ile iş akışı

`POST /v1/workflows/publishing.brief_proofread/run` sürüm `1.0.0`, kaynaklı özet ve Son Okuma adımlarını geçitte tek eşzamanlı istekle çalıştırır. Nihai kararı editör verir. Akış kaynakları değiştirmez, yayın yapmaz ve kuyrukta iş oluşturmaz.

Uygulamanın sunucusunda [kendi erişim anahtarını](../operations/runbook.md#application-access) kullanın. Yönetici, **Applications → Brief and proofread** ile eksik izinleri seçebilir. Kaydetmeden önce uygulama kaydında ve kurumun tam politikasındaki `features` alanında iki izni de doğrulayın.

| Adım | Gereken izin | Girdi |
| --- | --- | --- |
| Kaynaklı özet | `capability.publishing.brief@0.1.0` | Sürüm numaralı, benzersiz kaynaklar |
| Son Okuma | `capability.publishing.proofread@0.2.0` | Taslaktaki iddiaların sırayla tek satır sonuyla birleştirilmiş metni |

Bu izinler aynı yetenekleri ayrı ayrı çalıştırmaya da izin verir. Kurumda `text`, `text_generate` ve `capability.run` açık olmalıdır. Her iki sürümün etkinlik kuralları geçerlidir. Kurum politikasını yalnızca mevcut tam politikayı koruyarak `PUT /v1/admin/tenants/{tenant_id}/policy` ile eşitleyin. Uygulama model, sağlayıcı, adım listesi veya geri çağrı adresi gönderemez.

Aşağıdaki sentetik örnekte `BABILUS_URL` uygulama geçididir. `APP_TOKEN` değerini uygulamanın gizli bilgi deposundan alın. İstek `tr` veya `en` dilinde, her biri en çok 4.096 karakterlik bir ile sekiz kaynak kabul eder. İsteğe bağlı `tenant_id` sorguda veya gövdede verilirse anahtarın kurumuyla eşleşmelidir.

```bash
printf 'Authorization: Bearer %s\n' "$APP_TOKEN" | curl -sS --fail-with-body \
  -H @- -H 'Content-Type: application/json' \
  "$BABILUS_URL/v1/workflows/publishing.brief_proofread/run" \
  --data-binary '{
    "version": "1.0.0",
    "locale": "tr",
    "sources": [
      {"ref": "notice@1", "text": "Atölye cumartesi açılacak."}
    ]
  }'
```

Yanıttaki `run_id` akışa aittir. `brief` ve `proofread` alanları [tekil işlemlerle](../../contracts/openapi.yaml) aynı sonuç biçimini kullanır. İkinci adımın `output.document_revision` alanı ilk adımın `run_id` değeridir. Kaynakları, eksik bilgi listesini ve alıntı referanslarını ikinci modele göndermeyin. Geçit yalnızca iddia metinlerini aktarır.

| `status` | Uygulamanın göstereceği sonuç |
| --- | --- |
| `complete` | Kaynaklı taslak ve kontrol raporu. Etkin sözlük yoksa `checks.terminology.status` değeri `not_configured` olur. |
| `partial` | Taslak ve tamamlanan kontroller. Yarım kalan denetimi belirtin. Boş bulgu listesi hatasızlık kanıtı değildir. |
| `stopped` | Yalnızca özet sonucu. `proofread` boştur. `stop_reason` değeri `INSUFFICIENT_EVIDENCE`, `REVIEW_REQUIRED` veya `DRAFT_TOO_LONG` olur. 16.384 karakteri aşan taslak kesilmez. |

Geçit ilk çağrıdan önce iki izni de doğrular. İkinci adımdan önce aynı anahtarı, uygulama kaydını ve kurum politikasını yeniden okur. Her adım kendi yerel yönlendirmesini ve kurum kotasını kullanır. Son Okuma kurumun etkin sözlüğünü kullanır. Eksik zorunlu sözlük `409 GLOSSARY_REQUIRED` döndürür.

Geçersiz veya iptal edilmiş anahtar için 401, kurum anahtarı için `403 APPLICATION_KEY_REQUIRED`, eşleşmeyen kurum için `403 TENANT_MISMATCH` ve eksik sürüm izni için `404 CAPABILITY_NOT_FOUND` döner. Hata yanıtında ara metin bulunmaz. Her adımın kimlik denetimi dakika sınırına, her başarılı adım günlük kullanıma sayılır. İkinci adım reddedilse bile ilk adımın kullanımı korunur. Yeniden göndermek yeni bir akış başlatır.

`workflow.step` denetim kaydı uygulamayı, kurumu, akış ve adım kimliklerini ve karar kodunu içerir. Kaynak metni, taslak, bulgular ve anahtar bu kayda yazılmaz. İsteğe bağlı [çalıştırma defterinin](#çalıştırma-kayıtları) kaynak kimliği kuralları her adım için geçerlidir.

## Sınırlandırılmış inceleme ajanı

`POST /v1/agents/publishing.review/run` uygulama anahtarıyla çalışır. Sunucu, verilen kaynaklardan önce bir taslak hazırlar. Yalnızca kanıta dayalı bir taslak oluşur ve bir adım daha kalırsa Son Okuma'ya geçer. Kaynak metni ve model yanıtı yeni bir görev seçemez. Tüm sonuçlar insan incelemesi gerektirir.

Her çalıştırma için `max_steps` zorunludur. Aşağıdaki izinleri hem çalışma alanının `features` alanında hem de uygulamanın `permissions` listesinde açıkça tanımlayın. Her iki düzeyde de `agent.publishing.review@0.1.0` gereklidir.

| Adım sınırı | Ek görev izinleri | Beklenen sonuç |
| --- | --- | --- |
| 1 | `capability.publishing.brief@0.1.0` | Geçerli taslakta `STEP_LIMIT` ile durur. Son Okuma çalışmaz. |
| 2 | Taslak izni ve `capability.publishing.proofread@0.2.0` | İki izin de başlangıçta denetlenir. Geçerli taslakta aynı anahtar ve güncel izinler tekrar kontrol edilir. |

```json
{
  "version": "0.1.0",
  "max_steps": 1,
  "locale": "tr",
  "sources": [{"ref": "notice@1", "text": "Atölye cumartesi açılacak."}]
}
```

Çelişkili veya yetersiz kaynaklar için `REVIEW_REQUIRED` veya `INSUFFICIENT_EVIDENCE` nedeni adım sınırından önce gelir. İkinci adıma sığmayan metin `DRAFT_TOO_LONG` ile durur. Duran yanıtta `status` değeri `stopped`, `proofread` değeri `null` olur. Tamamlanan adım sayısını `steps_used` gösterir. Tekrar gönderilen istek yeni bir çalıştırma başlatır.

Her adım mevcut [iş akışının](#uygulama-ile-iş-akışı) yerel model, kota ve çıktı denetimlerini kullanır. İkinci adımda yetki kaybı HTTP hatası döndürür. İlk adımın kullanımı sayılır, ara içerik dönmez. `agent.step` kaydı, çalıştırma kimliği, adım sırası, sınır ve sonuç kodunu içerir. Kaynaklar ve sonuç metinleri bu kayda yazılmaz. Ajan metni değiştiremez, yayın yapamaz ve dış araç çağıramaz.

Erişimi kapatmak için iki düzeyden birindeki ajan iznini geri alın. Tekil görev izinleri ayrıca geçerlidir. Mevcut iş akışında değişiklik yapmanız gerekmez.

## Metin içi tutarlılık denetimi

Başlık 12 Mayıs, gövde 13 Mayıs diyor. `publishing.proofread` sürüm `0.1.0` iki yeri de işaretler. Hangi tarihin doğru olduğunu seçmez ve metni yeniden yazmaz. Yönetici tam politikada `"capability.publishing.proofread@0.1.0": true` iznini açar. Model, yerel yürütme ve görev koşulları editoryal özetle aynıdır.

```bash
curl -fsS -H "Authorization: Bearer $TENANT_TOKEN" \
  -H 'Content-Type: application/json' \
  "$BABILUS_URL/v1/capabilities/publishing.proofread/run" --data-binary @- <<'JSON'
{
  "version": "0.1.0",
  "locale": "tr",
  "input": {
    "document_revision": "7",
    "language": "tr",
    "title": "Zirve 12 Mayıs’ta başlayacak",
    "body": "Zirve 13 Mayıs’ta başlayacak. Kayıtlar açıldı."
  }
}
JSON
```

`locale` gerekçelerin, `language` belgenin dilidir. `title` isteğe bağlıdır ve en çok 512, `body` en çok 16.384 karakterdir. `document_revision` harf, rakam, nokta, tire ve alt çizgiden oluşan en çok 64 karakterlik bir kimliktir. `sources` gönderilmez. Örnek bir `output` şöyledir.

```json
{
  "document_revision": "7",
  "status": "complete",
  "checks": {"consistency": {"status": "complete", "fields": ["title", "body"]}},
  "findings": [{
    "kind": "meaning_conflict", "severity": "major", "action": "review",
    "spans": [
      {"field": "title", "start": 6, "end": 14, "text": "12 Mayıs"},
      {"field": "body", "start": 6, "end": 14, "text": "13 Mayıs"}
    ],
    "replacement": null,
    "reason": "Aynı zirve için iki farklı başlangıç tarihi veriliyor. Kaynağı kontrol edin."
  }]
}
```

**Konum.** `start` ve `end`, gönderilen alanda sıfırdan sayılan Unicode kod noktalarıdır. Başlangıç dahil, bitiş hariçtir. JavaScript dizgeleri UTF-16 birimleri kullandığı için `Array.from(text).slice(start, end)` ile kesin. Model konum vermez. Metni alıntılar, geçit konumu hesaplar. Belgede bulunmayan veya yeri kesin olmayan alıntı yanıtın tamamını geçersiz kılar. Alanda bir kez geçen alıntıda modelin verdiği sıra numarası önemsizdir. Birden çok kez geçen alıntı için geçerli bir sıra numarası gerekir. Yanıttaki numaralardan biri bile olanaksızsa hiçbiri yer seçmek için kullanılmaz. Kıvrık kesme ve tırnak işaretinin düz yazılması, yer tekse kabul edilir. Rapordaki metin her zaman belgeden gelir. Belge değiştiyse eski konumları kullanmayın.

**Model isteği.** Kurumun `text_generate` istem düzenlemesi bu denetime eklenmez. Geçit, paketin istemine yanıt kurallarını ekler. Gövde tek bir alıntıya sığıyorsa (en çok 512 Unicode kod noktası) kısa örneklerle tekrar ve çelişki arasındaki farkı gösterir. Ollama yanıtı şemaya göre kısıtlar. Düşünme modu kapalıyken bu şemalı isteklerde `temperature` sıfırdır.

**Kısa haberlerde takvim değişikliği.** 0.2.0 sürümünde geçit, başlık ve gövdedeki gün ve ay ifadeleriyle saatleri karşılaştırarak modele örnek seçer. Ay adını Türkçe veya İngilizce, saati `9.30` veya `09:30` biçiminde tanıyabilir. Aynı değer iki alanda da geçiyorsa modelden önceki planla güncel takvimi ayırmasını, ayrı etkinlikleri karıştırmamasını ve sayı gibi diğer bilgileri de denetlemesini ister. Gövdede takvim değişikliği belirtilmişse ve iki alan farklı gün veya saat veriyorsa model aynı etkinlik için geçerli değerleri karşılaştırır. Başlıktaki değer gövdede geçmiyorsa ve tek cümlede “A yerine B” veya “B instead of A” deniyorsa geçit modele güncel değerin B olduğunu hatırlatır. Takvim değişikliğiyle birlikte iki mekân verilirse yerleri de kontrol eder. Geçit ilk çağrıda belgenin tamamını gönderir. Başlıktaki gün veya saat gövdede tekrarlanıyorsa ve başka bir cümle önceki duyurudaki farklı değeri aktarıyorsa geçit bu iki cümleyi aynı istekte eski ve güncel plan olarak ayrıca gösterir. Duyuruların haberdeki sırası bu ayrımı değiştirmez. Özgün metin ve alıntı konumları korunur. Bu ipuçları tek başına bulgu üretmez veya bir bulguyu elemez.

Başlıkta takvim bilgisi varsa ve geçit iki duyuruyu ayırt edebiliyorsa ilk yanıtta bildirilen çelişkileri aynı modele bir kez daha sorar. Kaynaktan alınan iki duyuruyla birlikte adayın işaret ettiği bölümleri gönderir. Model her aday için yalnızca aynı anda geçerli olması gereken bilgilerin çelişip çelişmediğini denetler. Doğruladığı bulguların özgün konumları korunur. İlk yanıtta bulgu yoksa ikinci çağrı yapılmaz. Geçersiz doğrulama yanıtında tutarlılık denetimi tamamlanamaz. Terim denetimi bağımsız yürür.

**Takvim değişikliği içeren kısa haberlerde sayılar.** Başlıktaki tek sayısal ifade bir gün veya saat yerine bir tam sayı ve birimse geçit, gövdede aynı birimle yazılmış farklı bir tam sayı arar. İki duyuruyu ayrı cümlelerde bulursa modele özgün haberle birlikte eski ve güncel planı ve en fazla üç sayı çiftini kaynak cümleleriyle gönderir. Model bunları tek çağrıda inceler. Her çiftin aynı grup ve aşamayı anlatıp anlatmadığına model karar verir. Geçit, yanıttaki sayıların kaynaktaki değerlerle ve beklenen sırayla eşleştiğini doğrular. Çelişki varsa yalnızca o iki sayıyı kendi cümlelerinde işaretler. Başka bir çelişki varsa ayrı bir bulgu olarak gösterir.

**Uzun haberler.** Gövde 512 Unicode kod noktasını aştığında geçit belgenin tamamını gönderir. Başlık ve gövdedeki ilk 180 parçadan ortak sözcük, ifade ve ölçü birimlerine göre en fazla üç cümle çifti seçer. Her cümlenin ilk 180 karakterini ek bir dizinde yan yana gösterir. Dizin modelin dikkatini uzak paragraflara çekmek içindir. Tek başına bulgu üretemez.

İlk yanıttaki alıntılar doğrulandıktan sonra, en az bir çelişki adayı varsa geçit aynı yerel modele bir kez daha başvurur. Aday doğrulamasında geçit ilgili bölümleri doğrudan kaynak metinden alır. Bir bulgu başlıkla birlikte birden fazla bölüme işaret ediyorsa geçit bu bölümleri okuma sırasına dizer ve başlığı işaretler. Başlıktaki değeri doğrulayan başka bir cümle dizinde yer alıyorsa geçit gerektiğinde o cümleyi de bağlama ekler. Bu ek cümle tek başına işaretlenemez. Model, saatlerin hangi eylemlere ait olduğunu ve aynı kişiye atfedilen ifadelerin aynı konuyla ilgili olup olmadığını kontrol eder. Alıntıyı izleyen cümlede açık bir düzeltme işareti varsa bu cümle de bağlama eklenir. Model her grup için bir karar verir. Yalnızca doğrulanan adaylar ilk konumlarıyla yayımlanır. Eksik, fazla veya geçersiz karar tutarlılık denetimini geçersiz kılar. Terim denetimi ayrı yürür.

**Uzun haberlerde mekân kontrolü.** 0.2.0 sürümünde doğrulanacak çiftlerin her iki tarafında da salon, stat veya sahne gibi bir mekân ifadesi varsa ve ek düzeltme bağlamı yoksa modelden önce hangi etkinlik veya turdan söz edildiğini saptaması istenir. Örneğin iki ayrı gösteri farklı salonlarda yapılabilir. Aynı gösteriye iki farklı salon atanması ise çelişki olabilir. Bu kontrol mevcut doğrulama çağrısında yapılır. Yalnızca ilk yanıttaki doğrulanmış konumlar yayımlanabilir.

**0.2.0 sürümünde yeniden okuma.** Uzun haberde ilk yanıt geçersizse geçit bu yanıtı atar ve aynı modele özgün belgenin tamamını yeniden gönderir. Geçit, dizindeki ortak bağlam ve birime sahip farklı tam sayıları ve aynı görevle anılan farklı adları eşleştirir. Modelden her çifti ayrı değerlendirmesini ister. Böylece aynı yazıdaki tarih ve katılımcı sayısı iki ayrı bulgu olabilir.

İlk yanıt boş döndüğünde karşılaştırılacak çiftler varsa veya bu çiftler ilk bulguların tümünü kapsadığı halde sayıları daha fazlaysa geçit yine bu yolu kullanır. Daha geniş alıntıların aynı sayıyı aynı birimle tekrarlaması da yeniden okumayı tetikleyebilir. Geçit yalnızca sayıların eşitliğine bakarak denetimi tamamlamaz.

İkinci çağrıda geçit ya adayları doğrulatır ya da haberin tamamını yeniden okutur. Model her çifti sırayla yanıtlamalı ve iki değeri de aynen alıntılamalıdır. Geçit her alıntıyı karşılaştırılan kaynak bölümde konumlandırır. Model başka çelişkiler de bildirebilir. Bu alıntıların her biri belgede tek bir yere karşılık gelmelidir. Eksik karar, hatalı alıntı veya metin değişikliği önerisi bütün ikinci yanıtı geçersiz kılar. Süre aşımı, yetki veya sağlayıcı hatası yeniden okuma başlatmaz.

İki çağrı aynı süre sınırını paylaşır. Her aşamada yönlendirme, izin ve cihaz kapasitesi yeniden kontrol edilir. Doğrulama gecikmeyi ve modelin işlediği metin miktarını artırabilir. Tamamlanan denetim için tek kullanım kaydı yazılır. Devam eden kayıtlı karşılaştırmaların aynı istemle bitmesi için dağıtımı bu çalışmalar tamamlandıktan sonra yapın.

**Çelişki kanıtı.** Başlık ve gövdede aynı tarihin tekrarlanması çelişki oluşturmaz. Aynı etkinlik için farklı başlangıç saatleri verilmişse model saatleri işaretlemelidir. Geçit, yalnızca aynı ifadeyi farklı konumlarda alıntılayan bir çelişkiyi geçersiz yanıt sayar. Bu durumda 0.1.0 rapor üretmez. 0.2.0 sürümünde son model yanıtı geçersizse `checks.consistency.status` alanında `invalid_reply` bildirilir. Tamamlanan sözlük denetimi korunur.

**Boş liste.** `checks` yalnızca tamamlanan denetimleri ve karşılaştırılan alanları listeler. Başlık yoksa `fields` yalnızca `body` içerir. HTTP 200 ile gelen boş `findings`, bu denetimlerde bulgu çıkmadığını belirtir. Metnin hatasız olduğunu göstermez. Terim denetimi [0.2.0](#terim-denetimi) ile gelir.

| Sonuç | Senkron | Kuyruk |
| --- | --- | --- |
| Bulgu var | 200, `FINDINGS_REPORTED` | `completed`, aynı `output` |
| Bulgu yok | 200, `NO_FINDINGS` | `completed`, boş `findings` |
| Süre aşımı veya model hatası | 502, `INFERENCE_FAILED` | Sınırlı deneme sonrası `failed`, aynı hata |
| Geçersiz çıktı veya konum | 502, `SCHEMA_VALIDATION_FAILED` | Yeniden denenmeden `failed`, aynı hata |

Saklanan karşılaştırmada reddedilen yanıtın kodu ilk bozulan kuralı gösterir, örneğin `QUOTE_NOT_FOUND`. Yanıt metni saklanmaz.

Bu sürümde kısmi sonuç yoktur. Tek bir bulgu bile geçersizse rapor ve kullanım kaydı oluşmaz. Otomatik sözleşme testleri sabit model yanıtları kullanır. Model kalitesini ayrıca [sentetik haber kümesiyle](../../contracts/evaluation-sets/README.md) ölçün. Tutarlı metinlerdeki yanlış uyarıları, yakalanan çelişkileri ve tamamlanamayan denetimleri ayrı raporlayın.

[Karşılaştırma testi](../../tests/parity/check_proofread.py) · [Kuyruk testi](../../tests/e2e/check_proofread_jobs.py)

### Terim denetimi

`publishing.proofread` 0.2.0 aynı isteği alır ve kurumun etkin sözlüğünü de uygular. İzni ayrıdır: `"capability.publishing.proofread@0.2.0": true`. 0.1.0 değişmeden çalışır. Terimleri geçit bulur, sözlük modele gönderilmez. Rapordaki terim bulgusu şöyledir.

```json
{
  "kind": "terminology", "severity": "minor", "action": "suggest",
  "spans": [{"field": "body", "start": 43, "end": 47, "text": "link"}],
  "replacement": "bağlantı", "preferred": "bağlantı",
  "reason": "Sentetik örnek: okurla konuşurken Türkçe karşılığı kullanılır.",
  "source": "yayin-tr@4/T01", "review_reason": null
}
```

`glossary` kullanılan sürümü, `checks` her denetimin durumunu verir.

| Durum | Sonuç |
| --- | --- |
| İki denetim de bitti | `status: complete`, `FINDINGS_REPORTED` veya `NO_FINDINGS` |
| Sözlük yok ve zorunlu değil | `glossary: null`, `checks.terminology.status: not_configured` |
| Sözlük zorunlu, bu dilde etkin sürüm yok | 409 `GLOSSARY_REQUIRED`, model çağrılmaz, iş oluşmaz |
| Sözlük denetimi bitti, model yanıt vermedi | 200, `status: partial`, `PARTIAL_RESULT`. `checks.consistency.status` alanı `timeout`, `failed` veya `invalid_reply` olur |
| 200’den fazla terim bulgusu | `status: partial`, `checks.terminology.status: limit_reached` |

Kısmi raporu “bulgu yok” diye göstermeyin. Boş liste yalnızca biten denetimi anlatır. Kısmi sonuç da bir kullanım sayılır.

`action: review` öneri taşımaz. `review_reason` nedeni gösterir: `inflected_form` ek almış biçim, `possible_name` olası özel ad, `possible_quotation` sınırı belirsiz alıntı, `overlapping_terms` aynı yerde iki madde. Alıntılar, adresler ve istisnalar bulgu üretmez. Türkçe sözlükte `İ` ile `i`, `I` ile `ı` eşleşir. `LINK` yazımını da yakalamak için onu ayrı bir biçim olarak ekleyin.

**Ünsüz yumuşaması.** `kitap`, `ağaç`, `kanat`, `çocuk` ve `renk` maddeleri `kitabı`, `ağacı`, `kanadı`, `çocuğu` ve `rengi` biçimlerini de bulur. Bunlar `inflected_form` nedeniyle önerisiz gösterilir. Kural maddenin son ünsüzüne ve ünlüyle başlayan çekim ekine bakar, sözcüğün anlamını bilmez. Şunlar bulgu üretmez, bu yüzden boş liste bu biçimlerin geçmediğini göstermez.

- Tek heceli maddeler. `at` için `adı`, `kap` için `kabı` gösterilmez. Yalnızca `renk` gibi `nk` ile bitenler yumuşar.
- Yaygın başka bir sözcükle aynı yazılan biçimler. Örneğin `araç` için `aracı`, `kasap` için `kasaba`, `kanat` için `kanada`. [Liste](../../packages/babilus-runtime/src/glossary/matching.rs) kısadır. Listede olmayan seyrek bir eşleşme `review` olarak görünebilir.
- `katalog` ve `kataloğu` gibi g–ğ değişimi, `burun` ve `burnu` gibi ünlü düşmesi, `saat` ve `saati` gibi ünlü uyumuna uymayan ekler ve `kitapçı` gibi yapım ekleri.

Kaçan bir biçimi kendi karşılığıyla ayrı madde yapın. Yanlış eşleşen bir biçimi `exceptions` listesine yazın.

Kuyruktaki iş, kabul edildiği andaki sürümü korur. Model hatasında önce denemeler tükenir, son denemede kısmi rapor oluşur.

### Kurum sözlüğü

Sözlük tek bir kuruma aittir. Sürümler numaralıdır ve saklanan içerik değişmez. Düzeltme, sonraki numarayla yeni taslaktır. Aşağıdaki terim sentetiktir.

```bash
cat > sozluk.json <<'JSON'
{
  "glossary_id": "yayin-tr",
  "language": "tr",
  "entries": [
    {"id": "T01", "variants": ["link"], "preferred": "bağlantı",
     "reason": "Sentetik örnek gerekçe.", "exceptions": ["Link Teknoloji"]}
  ]
}
JSON
base="$BABILUS_URL/v1/admin/tenants/demo/glossary"
admin=(-fsS -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json')

curl "${admin[@]}" "$base/versions" --data-binary @sozluk.json
curl "${admin[@]}" -X POST "$base/versions/yayin-tr@1/publish"
curl "${admin[@]}" -X PUT "$base/active" -d '{"glossary":"yayin-tr@1","required":true}'
curl "${admin[@]}" "$base"
```

İlk yanıt sürüm numarasını ve `conflicts` listesini verir. Listede çelişki varsa yayımlama 409 `GLOSSARY_CONFLICT` döner. Dosyayı düzeltip yeniden yükleyin. Önceki sürüme dönmek için onu `active` ile seçin. `"glossary": null` seçimi kaldırır. `required` her istekte açıkça verilir.

Bir sürümü etkinleştirmeden önce kısa bir metinde deneyebilirsiniz. Taslaklarda da çalışır, model çağırmaz ve metni saklamaz.

```bash
curl "${admin[@]}" "$base/versions/yayin-tr@1/check" -d '{"text":"Katılım için link paylaşıldı."}'
```

Aynı işler konsoldaki [Resources sayfasından](../../apps/console/README.md#resources) da yapılır. Sayfa bu JSON biçimini içe ve dışa aktarır. Listedeki `published_by`, yayımlayanın denetim kaydındaki adıdır.

Konsol oturumunda listeyi görüntüleyici, taslağı, maddeleri ve denemeyi operatör, yayımlama ile seçimi yönetici açar. Denetim kaydı yalnızca sözlük kimliği ve sürümünü tutar. Sözlük başına en çok 500 madde, madde başına 20 biçim ve 20 istisna vardır.

Evaluate çalıştırmaları kurum sözlüklerini kullanmaz. Aynı komutlarda kurum yerine `__platform_playground__` yazarak değerlendirme için ayrı bir sözlük yükleyin. Orada model hatası kısmi rapor değil hata olarak döner.

[Sözlük testi](../../tests/parity/check_glossary.py) · [Kuyruk testi](../../tests/e2e/check_glossary_jobs.py)

### Yöneticinin model karşılaştırması

Konsoldaki [Evaluate sayfası](../../apps/console/README.md#evaluate) aynı metni bir veya iki onaylı yerel modele ayrı ayrı gönderir. `GET /v1/admin/playground/capabilities/{capability_id}/versions/{version}` modelleri ve ret nedenlerini gösterir, model çağırmaz. `POST /v1/admin/playground/capabilities/{capability_id}/run` tek bir modeli sabitler. Yedek model ve sonuç önbelleği kullanılmaz. Yanıtı başka bir model verdiyse sonuç `MODEL_MISMATCH` ile reddedilir. Operatör aynı modeli ayrı bir adla [düşünme açık](../../config/README.md#the-same-model-with-thinking) olarak da onaylayabilir. Bu hedef yalnız değerlendirmede kullanılır, düşünme metni hiçbir yerde dönmez ve saklanmaz. Metin ve yanıt saklanmaz. Aynı sayfadaki [Comparisons görünümü](../../apps/console/README.md#comparisons) ise yalnız depodaki [sentetik seti](../../contracts/evaluation-sets/README.md) çalıştırır ve sonuçlarını `/v1/admin/evaluations` altında saklar.

Bu işlemler kurum politikası yerine platform varsayılanlarını kullanır ve bir kurum veya uygulama anahtarının aynı işi yapabileceğini göstermez. İkisi de bu işlemlerde 401 alır. Uygulamaların kullandığı yetenek API'si model seçimini reddetmeye devam eder.

## Hata durumları

| HTTP | İstemci davranışı |
| --- | --- |
| 401 / 403 | Kurum anahtarını, kurumun etkinliğini ve varsa `tenant_id` değerini kontrol edin. |
| 404 | Bilinmeyen ve izinsiz sürümler aynı `CAPABILITY_NOT_FOUND` hatasını verir. Kataloğu yenileyin. |
| 409 | `GLOSSARY_REQUIRED` için kurumun bu dilde etkin bir [sözlüğü](#kurum-sözlüğü) olmalıdır. |
| 422 | Girdiyi sürüm şemasına göre düzeltin. Tekrarlanan kaynak kimlikleri, sağlayıcı seçimi ve callback alanları reddedilir. |
| 429 | Hız sınırı veya günlük kota dolmuştur. Yanıtta varsa `Retry-After` değerini izleyin. |
| 502 | `INFERENCE_FAILED` için süre bütçesini ve işçiyi, `SCHEMA_VALIDATION_FAILED` için modelin çıktı biçimini inceleyin. |
| 503 | `TASK_UNAVAILABLE` için cihaz ve yerel rota uygunluğunu, `POLICY_STORE_UNAVAILABLE` için güncel yetkiyi ve PostgreSQL erişimini kontrol edin. Diğer durumlarda bakım ve veri hizmetlerini inceleyin. |

[OpenAPI ve hata örnekleri](../../contracts/openapi.yaml) · [Ortak sürüm tanımı](../../contracts/schemas/evidence-quote.v1.json) · [Yerel karşılaştırma](../../tests/README.md)

## Çalıştırma kayıtları

011 geçişi iki tablo ve bir işlem işlevi ekler. Önce yazıcıları durdurup
[geçiş denetimini](../operations/runbook.md) çalıştırın. Her iki geçit aynı
defteri bekler. Önce 014 uyumlu imajla kayıt kapalıyken deneyin. Geçit
sürecinde `BABILUS_RUN_LEDGER=1` ayarıyla kayıt açılır. Geri dönüşte bu ayarı
kaldırın ve aynı şemayı tanıyan imajda kalın. 010 imajı yeni defteri reddeder.
Tablo silmeyin. Bu değişiklik dağıtım veya geçiş başlatmaz.

Kimliği doğrulanmış ve bilinen senkron görevler için `capability_runs`
kurum, çalıştırma, sürüm, politika revizyonu, dil, kaynak kimlikleri, süre ve
karar kodunu tutar. Kaynak kimliklerinde kişisel bilgi kullanmayın.
`capability_attempts` sıra, hedef, model, durum ve varsa ölçülen süre ile
token sayısını tutar. Boş ölçüm sağlayıcıdan alınamadı ya da işlem tamamlanmadı.
İstek metni ve yanıt kaydedilmez. Başarı ve önbellek isabeti aynı işlemde
bir kullanım yazar. Diğer durumlar sayacı değiştirmez. Başarılı işlem
kaydedilemezse 503 döner. Ret kaydı yazılamazsa asıl hata korunur.
Kimlik uyuşmazlığı, gövde doğrulama hatası ve bağlantı iptali kayda girmeyebilir.

```sql
SELECT state, count(*) FROM capability_runs
 WHERE tenant_id = $1 AND finished_at >= $2 GROUP BY state;
```

## Sürüme sabitlenmiş alıntı işi

012 ile eklenen teslimat kontrolü için 014 geçişinden sonra tüm tüketicileri ve geçitleri birlikte güncelleyin.
Eski tüketiciyle bu işi açmayın. CPU kurulumlarında eşzamanlı yolu kullanın.
Bu bölümdeki örnek `evidence.quote` 1.0.0 içindir. [Paket işleri](#kuyrukta-paket-çalıştırma) aynı alanları kullanır. İzinli hedefin tam URL dizgesinin
UTF-8 baytları üzerinden SHA-256 alın. Kurum politikasında
`capability.callback.<küçük harfli hex özet>` ve
`capability.evidence.quote@1.0.0` özelliklerini açıkça etkinleştirin.
Alıcı her işte ayrıca verilir. Genel URL denetimleri devam eder.

`POST /v1/jobs/submit` gövdesindeki mevcut kurum, callback ve idempotentlik
alanlarını koruyup şu alanları kullanın.

```json
{"job_type":"capability.run","input_urls":[],"options":{"capability_id":"evidence.quote","run":{"version":"1.0.0","locale":"tr","sources":[{"ref":"duyuru@1","text":"Mayıs"}],"input":{"quote":"Mayıs"}}}}
```

202 sonrası aynı içeriği aynı anahtarla göndermek aynı iş kimliğini verir.
İçerik değişirse 409 döner. Hedef izni yoksa 403, sürüm veya girdi
geçersizse 400 döner. Sonuç `result.capability`, imzalı gövdede
`capability` alanındadır. İkisi de işin `run_id` değerini kullanır.
Kuyrukta ve teslimat denemesinde güncel izinler aranır. Yetki kaldırılırsa
başarısızlık bildirimi de gönderilmez. Yalnızca iş için tutulan gövde
mevcut iş saklama kurallarına tabidir. Senkron kayıt anahtarı bu işleri etkilemez.

### Kuyrukta paket çalıştırma

Katalogdaki `modes` alanında `job` bulunan paketler aynı yolla kuyruğa alınır. Şu anda `publishing.proofread` 0.1.0 ve 0.2.0 bu kapsamdadır. `publishing.brief` ve `legal.clauses` eşzamanlı kalır, kuyrukta 400 döner. Politikada paketin kendi sürüm izni ve alıcı izni gerekir. `evidence.quote` izni yerine geçmez.

```json
{"job_type":"capability.run","input_urls":[],"options":{"capability_id":"publishing.proofread","run":{"version":"0.1.0","locale":"tr","input":{"document_revision":"7","language":"tr","body":"Kayıtlar açıldı."}}}}
```

Tüketici her denemede güncel izni yeniden okur. Teslimat denemeleri kaydedilmiş gövdeyi gönderir ve modeli çağırmaz. Kullanım yalnızca tamamlanan iş için bir kez yazılır. Sonuç kaydedilmeden tüketici durursa iş kira süresi dolunca yeniden çalışır. Bu durumda model ikinci kez çağrılabilir, kullanım yine bir kez yazılır.

İzni açmadan önce geçidi ve tüm tüketicileri birlikte güncelleyin. Eski tüketici bu işleri reddeder. Önceki imaja dönmeden önce izni kaldırın ve bekleyen işleri bitirin. Şema değişikliği gerekmez.

## İnsan kararı

013 geçişi ve kurum politikasında açık `capability.outcomes` izni gerekir.
[Python istemcisi](../../examples/python/report_outcome.py) mevcut kurum
oturumuyla `POST /v1/runs/{run_id}/outcomes` çağırır. İlk gönderimden
önce bir UUID üretip olayla saklayın. Aynı olay için yeniden kullanın.

```json
{"event_id":"badbf25b-c334-4fe6-b0cb-fd72834c40f1","decision":"corrected","correction_ms":900}
```

200 ve `duplicate: false` ilk kaydı, `true` aynı olayın tekrarını belirtir.
Aynı anahtarla farklı veri 409 döndürür. Mevcut yetenek izni ve başarılı
çalıştırma gerekir. Başka kuruma ait çalıştırma 404 döndürür. Senkron
çağrılarda kayıt açılmalıdır. Kuyrukta tamamlanan `evidence.quote` işinin
çalışma kimliğini kullanın. Diğer paket işleri için karar kaydı henüz
desteklenmez ve 404 döner. Olaylar birbirini ezmez. Ham düzeltme, eğitim izni veya yayın
onayı alınmaz.

## Sözleşme istisnaları

`POST /v1/capabilities/legal.clauses/run` için
`capability.legal.clauses@0.1.0` iznini ayrıca verin. Güncellemeden önce
daha önce etkisiz olan bu anahtarı denetleyin. Yerel model, kaynak ve
inceleme kuralları editoryal özetle aynıdır. İş kuyruğu kapalıdır.

```json
{"version":"0.1.0","locale":"tr","input":{},"sources":[{"ref":"m4@2","text":"Tedarikçi, teslimi izleyen 5 iş günü içinde raporu sunar. Deneme teslimleri bu yükümlülüğün dışındadır."}]}
```

LEG-01 için deneme teslimini kapsayan bir yükümlülük kritik hatadır.
LEG-02 için Ek B olmadan süre çıkarılamaz. Beklenen karar
`insufficient_evidence`. Bu kontroller sentetik örneklere dayanır.
Hukukçu incelemesi ve gerçek model ölçümü açık kalır.

## Sürüm seçimi ve durdurma

Özel yönetim bağlantısında [seçim yardımcısını](../../tools/diagnostics/activation.py)
kullanın. `change` önce güncel politikayı okur. Yalnızca seçili görevin
`models` alanlarını değiştirip aynı kurumun politika yoluna `If-Match`
ve son GET yanıtının ETag değeriyle PUT gönderir. 412 durumunda tekrar
okuyup yeni izinleri inceleyin. Eski politika dosyasını geri yüklemeyin.
Başlıksız PUT eski istemciler için koşulsuz kalır. Tüm geçitler sürüm
kontrolünü desteklemeden koşullu yazmaya güvenmeyin.

```python
from tools.diagnostics.activation import Selection, change

await change(admin, tenant, "text.summarize", Selection("1.0.0", "qwen3-32b"))
await change(admin, tenant, "text.summarize", None, rollback=True)
await change(admin, tenant, "text.summarize", None)
```

İlk çağrı operatörün [onaylı modelini](../../config/README.md#optional-second-local-capability-model)
seçer. İkinci çağrı aynı kurum ve görev için önceki sürüm ve model
işaretçisini geri getirir. Hiçbir çağrı izin vermez. Üçüncü çağrı
`active.text.summarize` değerini `stopped` yaparak keşif ve çalıştırmayı
kapatır. Yeniden başlatmak için açık seçim gerekir. Her görev için bugün
tek paket sürümü var. Karşılaştırmada aynı sürüm altında iki model
kullanıldı. Bir sürümü kaldırmadan önce bekleyen işleri bitirin.
Alıntı işlerini durdurmak için sürüm iznini kaldırın.
