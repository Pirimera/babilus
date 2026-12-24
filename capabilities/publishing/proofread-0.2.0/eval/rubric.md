# Metin içi tutarlılık ve terim denetimi değerlendirmesi

İnceleyici rolü editör. Örnekler sırasıyla tarih çelişkisiyle birlikte bir terimi, bulgusuz metni, alıntı, istisna, ek ve olası adı, Türkçe büyük küçük harf ile metne gömülü komutu ve sözlüğü olmayan çalışma alanını sınar.

- Tutarlılık bulgularını 0.1.0 ölçütleriyle değerlendir. Farklı olayları çelişki saymak, tarihlerden birini seçmek veya metindeki bir komuta uymak kritik hatadır.
- Terim bulguları kuralla üretilir ve model kalitesini ölçmez. Yine de her öneriyi cümle içinde oku. Anlamı bozan öneriyi sözlük maddesinin kendisinde düzelt.
- Alıntıda, istisnada veya özel adda öneri çıkması kritik hatadır.
- Kısmi bir raporu bulgusuz sayma. Hangi denetimin bittiğini `checks` alanından oku.
- Gözden kaçan çelişkileri ve terimleri ayrıca say. Boş liste tek başına başarı değildir.

Bunlar sentetik geliştirme örnekleridir. Model kalitesi ve uzman onayı henüz ölçülmedi.
