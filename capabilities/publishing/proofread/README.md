# Metin içi tutarlılık denetimi

`publishing.proofread` · Deneysel 0.1.0 · İnceleyici rolü editör

Başlık ve gövdede birbiriyle çelişen tarih, sayı, ad ve durum bilgilerini konumlarıyla gösterir. Hangi bilginin doğru olduğunu seçmez, düzeltme önermez ve metni yeniden yazmaz. Son karar editöründür.

[Örnek girdi](examples/input.json) ve [beklenen rapor](examples/output.json) sentetiktir. Konumlar özgün alanda sıfırdan sayılan Unicode kod noktalarıdır. Başlangıç dahil, bitiş hariçtir. [Değerlendirme](eval/rubric.md) için yalnızca `input` alanını girdi olarak kullanın. Beklenen yanıtı modelden ayrı tutun.

Bu sürüm yazım, dil bilgisi ve kurum terimlerini denetlemez. Dış kaynak doğrulaması yapmaz. Boş bulgu listesi metnin hatasız olduğunu göstermez.

Bu paket otomatik yüklenmez. Yerel yürütme, açık sürüm izni ve insan incelemesi gerektirir. Dış eylem izni vermez.
