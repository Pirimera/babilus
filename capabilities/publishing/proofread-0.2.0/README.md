# Metin içi tutarlılık ve terim denetimi

`publishing.proofread` · Deneysel 0.2.0 · İnceleyici rolü editör

[0.1.0](../proofread/README.md) sürümündeki tutarlılık denetimine kurum sözlüğüyle terim denetimi ekler. Terimleri model değil geçit bulur. Sözlüğün tamamı modele gönderilmez, rapora yalnızca metinde bulunan maddeler girer.

- Alıntılar, adresler ve sözlükte istisna sayılan adlar değişmez.
- Ek almış bir biçim, olası bir ad veya sınırı belirsiz bir alıntı `review` olarak gösterilir ve öneri taşımaz.
- `glossary` kullanılan sürümü, `source` maddeyi gösterir. Örnek: `yayin-tr@4/T01`.
- `status: partial` bir denetimin bitmediğini gösterir. Bu durumda boş liste “bulgu yok” anlamına gelmez.

[Örnek girdi](examples/input.json) ve [beklenen rapor](examples/output.json) sentetiktir. [Değerlendirme](eval/rubric.md) örnekleri kendi sentetik sözlüklerini taşır ve hiçbir kurumun yazım kurallarını yansıtmaz. Örnek girdi, sözlüğü olmayan bir çalışma alanında terim bulgusu üretmez.

Bu paket otomatik yüklenmez. Yerel yürütme, açık sürüm izni ve insan incelemesi gerektirir. Dış eylem izni vermez. [Sözlük yükleme](../../../docs/development/capability-api.md#kurum-sözlüğü)
