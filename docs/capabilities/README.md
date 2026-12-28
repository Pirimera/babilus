# Babilus yetenek kataloğu

[Ürün yol haritası](../roadmap/README.md) · [Paket yazma rehberi](PACK.md)

**Altı referans tasarımı ve 24 genişleme adayı.** Her alan sayfasında bir görevin girdisi, işleme kuralı, çıktısı, durma koşulu, insan kararı ve iki sentetik örneği var. Ardından dört ek fikir geliyor. İlk kullanılabilir alan paketi [kaynak gösteren editoryal özettir](../development/capability-api.md#kaynaklı-editoryal-özet). [Madde çıkarımı](legal.md) aynı eşzamanlı yolda kullanılabilir. [Metin içi tutarlılık denetimi](publishing.md#metin-içi-tutarlılık-denetimi) eşzamanlı veya kuyrukta çalışır. Diğer dört örnek öneri aşamasındadır. Bugünkü API kapsamı için [OpenAPI](../../contracts/openapi.yaml) geçerlidir. Çalışma sırasını [yol haritası](../roadmap/README.md) gösterir.

| Alan | İlk paket | Özellikle sınanacak konu | Durum |
|---|---|---|---|
| [Yayıncılık](publishing.md) | `publishing.brief` · Kaynak gösteren editoryal özet | Düzeltmeler, çelişki ve kaynak sadakati | Deneysel |
| [Hukuk](legal.md) | `legal.clauses` · Sözleşme yükümlülükleri ve istisnalar | Madde, istisna ve eksik ek | Deneysel, uzman kabulü bekliyor |
| [Mali işler](finance.md) | `finance.invoice_match` · Fatura ve sipariş farklarını açıklama | Doğrulanmış sayılar ve inceleme | Öneri |
| [İnsan kaynakları](hr.md) | `hr.policy_answer` · Kurum politikası için kaynaklı yanıt | Yetki, geçerlilik ve kişisel karar sınırı | Öneri |
| [Satış](sales.md) | `sales.follow_up` · Görüşme sonrası takip taslağı | İhtiyaç ve taahhüt ayrımı | Öneri |
| [Pazarlama](marketing.md) | `marketing.claim_check` · Kampanya iddialarını kanıtla karşılaştırma | İddianın kapsamı ve kanıt bağı | Öneri |

[Çalışan yetenek API’si](../development/capability-api.md) · [Deneysel paket dosyaları](../../capabilities/README.md) · [Çevrimdışı örnek](../../examples/quickstart/README.md)

## Bir yeteneği nasıl okumalı?

Bir **yetenek** (capability), belirli bir iş adımı için girdiyi, beklenen çıktıyı, yetki sınırlarını ve kalite örneklerini tanımlar. **Paket**, bu tanımın dil dosyaları ve testlerle birlikte dağıtılan sürümüdür. **Çalıştırma**, bir kurumun izinleri altında belirli bir sürümün tek kullanımına karşılık gelir.

Örneğin hukukçu sözleşmedeki bir istisnayı çıkarır. Mali işler bu istisnayı yalnızca yetkili uygulama paylaşırsa görebilir. Aynı altyapıda çalışmaları otomatik erişim sağlamaz.

### Ortak yetenekler

| Ortak işlem | Tekrar kullanılacağı alanlar | Paylaşılan davranış |
|---|---|---|
| Kaynağa dayalı özet | Yayıncılık, İK, satış | Bölüm ve sürüm göster, eksik bilgiyi belirt. |
| Madde ve koşul çıkarımı | Hukuk, mali işler, satış | Tarafı, koşulu, istisnayı ve eylemi ayrı tut. |
| Sürüm karşılaştırması | Hukuk, İK, yayıncılık | Eski ve yeni sürümü karıştırma, geçerlilik belirsizse dur. |
| İddia ve kanıt eşleştirme | Pazarlama, yayıncılık, satış | Kaynağın desteklediği sınırı göster. Kanıtsız genelleme yapma. |
| Fark açıklaması | Mali işler, pazarlama | Hesaplama uygulamada yapılır. Model verilen sonucu açıklar. |
| İncelemeye yönlendirme | Tüm alanlar | Sorunlu maddeyi, nedeni ve eksik kanıtı göster. Yetkili kişi karar verir. |

Bunlar ortak davranışlardır. Çekirdek, paket adını inceleyerek departman kuralı çalıştırmaz. Paketler istemi, şemayı ve örnekleri değiştirir. Kurumun kendi kuralı veya hesabı gerektiğinde uygulama doğrulanmış sonucu girdi olarak sağlar.

## Birden fazla alanı birlikte denemek

**Senaryo · Bir ürün güncellemesinin duyurulması.** Bu örnekte iş akışını ve her adımın paylaşım kararını kurumun uygulaması yönetir.

| Sıra | Adım | Sonraki ekibe geçebilecek veri | Durma koşulu |
|---|---|---|---|
| 1 | Satış, görüşme notlarından müşteri talebini ayırır. | Onaylanmış, kişi bilgisi içermeyen ihtiyaç özeti | Talep, verilmiş söz gibi görünüyorsa düzeltme istenir. |
| 2 | Hukuk, kullanım koşullarındaki istisnaları çıkarır. | Hukukçunun dış iletişim için onayladığı sınırlamalar | Geçerli metin veya gerekli ek yoksa akış durur. |
| 3 | Pazarlama, taslaktaki ölçülebilir iddiaları kanıtlarla karşılaştırır. | Uzmanın onayladığı ifade, kapsam ve kaynak sürümü | Pilot sonucu bütün müşterilere genelleniyorsa iade edilir. |
| 4 | Yayıncılık, bu bölümlerden kaynaklı duyuru taslağı çıkarır. | Editörün onayladığı son metin | Kaynak değişirse yeniden inceleme istenir. |
| 5 | İK, çalışanlara açık yönergeyi kullanarak iç süreç sorusunu yanıtlar. | Çalışanın erişebildiği genel adımlar | Satış notları veya özel hukuk görüşü istenirse paylaşılmaz. |

Mali işler için ayrı bir deneme, sipariş koşulundan fatura farkına kadar ilerler. İki akışı zorunlu olarak birleştirmemek, kapsam dışı verinin taşınmasını önler.

## Yeni paket önerme

1. Bir süreç sahibi ve görev seç. Başarıyı, sistemin ne zaman duracağını ve kararın kimde kalacağını birer cümleyle yaz.
2. Aynı iş için bir olumlu, bir eksik veya çelişkili ve bir yetkisiz örnek hazırla. Gerçek belge, kişisel kayıt, hizmet anahtarı veya canlı adres ekleme.
3. [Paket rehberindeki](PACK.md) biçime göre şema, dil, değerlendirme ve izin ihtiyacını yaz. Gerekiyorsa yeni kaynak erişimini ayrı incelemeye çıkar.
4. Alan uzmanıyla doğrulanacak örnekleri geliştirme örneklerinden ayır. En az bir başarısız adayın neden kabul edilmediğini belgele.
5. Bakım sahibi, geçiş yöntemi, bilinen sınırlar, örneklerin kullanım hakkı ve son doğrulama tarihini ekle. Desteksiz bir dil veya modele destek etiketi verme.

İlk sürümde her çıktı insan incelemesi gerektirir. Örneğin teknik olarak geçerli bir JSON cevabı ödeme, çalışan kararı, müşteri iletişimi, sözleşme kabulü veya yayın yetkisi vermez.
