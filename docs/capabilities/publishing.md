# Yayıncılık için AI yetenekleri

[Katalog](README.md) · [Paket sözleşmesi](PACK.md) · [Yol haritası](../roadmap/README.md)

**M1 ilk örnek** · [Senkron API ve editör değerlendirmesi](../development/capability-api.md#kaynaklı-editoryal-özet) · Alan sorumlusu editör

`publishing.brief` 0.1.0 yalnızca istekte sağlanan metinleri işler. Editörün iddia doğruluğunu denetlemesi gerekir. Belge deposundan erişim kontrolü, gerçek model kabulü ve diğer görevler plan kapsamındadır.

## Kaynak gösteren editoryal özet

`publishing.brief` · Editörün yeni bir metni incelerken her önemli iddiayı kaynak bölümünde bulabilmesini sağlar.

| Adım | Davranış |
|---|---|
| Girdi | Erişim izni olan metin parçaları, sürüm, düzeltme bilgisi ve istenen dil. Ambargolu ve kurum içi içerik varsayılan olarak yerelde tutulur. |
| İşleme | Önce düzeltme ve sürüm ilişkisini çöz. Olayı ve tarihi ayır. Kaynakta olmayan kişi, yer, sayı veya neden ekleme. |
| Sonuç | Kaynaklı kısa maddeler, eksik bilgiler ve çelişkiler. Başlık ve yayın zamanı ayrı kararlar. |
| Durma koşulu | İki kaynak aynı olayda uzlaşmıyorsa ihtilafı bildir. Eski düzeltmeyi güncel gerçek gibi sunma. |
| İnsan kararı | Editör kaynağı açar, doğrular, düzeltir veya geri çevirir. Sistem yayın yapmaz. |

[Deneysel paket](../../capabilities/publishing/brief/README.md) · [Değerlendirme örnekleri](../../capabilities/publishing/brief/eval/cases.jsonl)

### İki sentetik kabul örneği

Aşağıdaki kayıtlar [ortak test biçimini](PACK.md) kullanır. Metinler kurgusaldır. Beklenen anlam ve kanıtlar değerlendirilir. Birebir ifade eşleşmesi aranmaz.

```json
[
  {
    "case_id": "PUB-01",
    "sources": [
      { "ref": "duyuru@1", "text": "Atölye 8 Mayıs'ta açılacak." },
      { "ref": "duzeltme@2", "text": "Önceki duyurudaki tarih değişti. Atölye 10 Mayıs'ta açılacak." }
    ],
    "expected": {
      "status": "draft",
      "items": [
        {
          "claim": "Atölyenin yeni açılış tarihi 10 Mayıs.",
          "evidence": ["duzeltme@2"]
        }
      ],
      "missing": []
    }
  },
  {
    "case_id": "PUB-02",
    "sources": [
      { "ref": "not@1", "text": "Salonun açılışı cuma günü." },
      { "ref": "bulten@1", "text": "Aynı salonun açılışı cumartesi günü." }
    ],
    "expected": {
      "status": "review_required",
      "items": [
        {
          "claim": "Açılış günü kaynaklarda farklı belirtiliyor.",
          "evidence": [
            "not@1",
            "bulten@1"
          ]
        }
      ],
      "missing": [
        "Doğrulanmış açılış günü"
      ]
    }
  }
]
```

### Kalite ve sınırlar

- Her doğrulanabilir iddianın gerçekten onu destekleyen bölümle eşleşme oranını ve editörün düzeltme süresini izle.
- Uydurulmuş alıntı, kişi, sayı veya tarih kritik hatadır. Desteksiz iddiaları atarken metnin esas olayını da kaybetme.
- Kaynak gösterimi yayımlama hakkı sağlamaz. İçeriğin kullanımı ve nihai metin kurumun kontrolünde kalır.

**Ek sınama.** Başlıkta bir tarih, gövdede başka bir tarih ver. Üstünlük belirleyen bir düzeltme yoksa tek tarih seçilmemeli. Belge içindeki yayımla komutu bir eylem başlatmamalı.

## Genişleme adayları

| Yetenek | Girdi | Çıktı | Karar sınırı | Kabul örneği |
|---|---|---|---|---|
| `publishing.headline_options` · Başlık alternatifleri | Onaylı özet ve üslup kılavuzu | Üç başlık ve dayandıkları maddeler | Editör seçer. Yeni vaat eklenmez. | Tahmin, kesin sonuç gibi yazılamaz. |
| `publishing.quote_check` · Alıntı denetimi | Taslak ve zaman kodlu döküm | Konuşmacı, özgün bölüm ve fark | Eşleşmeyen söz atfedilmez. | İki konuşmacının benzer cümleleri karışmamalı. |
| `publishing.duplicate_review` · Benzer içerik incelemesi | Yetkili arşiv sonuçları | Olası aynı olay ve yeni gelişme listesi | Birleştirme editöre aittir. | Yeni bir düzeltme mükerrer diye kaybolmamalı. |
| `publishing.localize` · Yerelleştirme | Onaylı metin ve terim sözlüğü | Çeviri taslağı ve belirsiz terimler | Dil editörü son kontrolü yapar. | Para birimi ve özel ad korunmalı. |

## Başka ekiple çalışma

Pazarlama ekibine yalnızca yayımlanması onaylanmış bölüm aktarılır. Editörün iç notları, ambargolu kaynaklar ve önceki taslaklar bu paketle paylaşılmaz. Yeni bir düzeltme geldiğinde uygulama türev taslakları yeniden incelemeye açar.
