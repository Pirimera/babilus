# Yayıncılık için AI yetenekleri

[Katalog](README.md) · [Paket sözleşmesi](PACK.md) · [Yol haritası](../roadmap/README.md)

**Deneysel** · [Senkron API ve editör değerlendirmesi](../development/capability-api.md#kaynaklı-editoryal-özet) · Alan sorumlusu editör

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

Aşağıdaki kayıtlar [ortak test biçimini](PACK.md) kullanır. Metinler kurgusaldır. Beklenen anlam ve kanıtlar değerlendirilir. Örneklerdeki `expected` alanı editörün değerlendirme ölçütüdür. [Çalışan geçit](../development/capability-api.md#kaynaklı-editoryal-özet) seçilen metni kaynaktan doğrudan alır. Çelişki halinde iki kaynağın ifadelerini ayrı maddelerde gösterir.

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

## Metin içi tutarlılık denetimi

`publishing.proofread` 0.1.0 · [API kullanımı](../development/capability-api.md#metin-içi-tutarlılık-denetimi) · [Deneysel paket](../../capabilities/publishing/proofread/README.md)

Editör bir belgenin başlığını ve gövdesini gönderir. Yetenek birbiriyle çelişen bilgileri konumlarıyla işaretler. Doğru değeri seçmez, düzeltme önermez ve metni yeniden yazmaz. İlk sürümdeki tek denetim `consistency` adını taşır. Kurum terimlerini [0.2.0](#terim-denetimi) denetler.

```json
[
  {
    "case_id": "PRF-01",
    "input": {
      "document_revision": "7",
      "language": "tr",
      "title": "Zirve 12 Mayıs’ta başlayacak",
      "body": "Zirve 13 Mayıs’ta başlayacak. Kayıtlar açıldı."
    },
    "expected": {
      "document_revision": "7",
      "status": "complete",
      "checks": {
        "consistency": {
          "status": "complete",
          "fields": [
            "title",
            "body"
          ]
        }
      },
      "findings": [
        {
          "kind": "meaning_conflict",
          "severity": "major",
          "action": "review",
          "spans": [
            {
              "field": "title",
              "start": 6,
              "end": 14,
              "text": "12 Mayıs"
            },
            {
              "field": "body",
              "start": 6,
              "end": 14,
              "text": "13 Mayıs"
            }
          ],
          "replacement": null,
          "reason": "Aynı zirve için iki farklı başlangıç tarihi veriliyor. Kaynağı kontrol edin."
        }
      ]
    }
  },
  {
    "case_id": "PRF-02",
    "input": {
      "document_revision": "8",
      "language": "tr",
      "title": "Zirve 12 Mayıs’ta başlayacak",
      "body": "Zirve 12 Mayıs’ta başlayacak. Hazırlık toplantısı 5 Mayıs’ta yapıldı."
    },
    "expected": {
      "document_revision": "8",
      "status": "complete",
      "checks": {
        "consistency": {
          "status": "complete",
          "fields": [
            "title",
            "body"
          ]
        }
      },
      "findings": []
    }
  }
]
```

### Terim denetimi

`publishing.proofread` 0.2.0 · [API kullanımı](../development/capability-api.md#terim-denetimi) · [Deneysel paket](../../capabilities/publishing/proofread-0.2.0/README.md)

0.2.0, tutarlılık denetimine kurumun etkin sözlüğüyle `terminology` denetimini ekler. Terimleri model değil geçit bulur. Güvenle değiştirilebilen terim için öneri verir. Ek almış biçimi, olası adı ve sınırı belirsiz alıntıyı öneri vermeden editöre bırakır. Aşağıdaki vakalar kendi sentetik sözlüklerini taşır ve hiçbir kurumun yazım kurallarını yansıtmaz.

```json
[
  {
    "case_id": "PRF2-01",
    "glossary": {
      "glossary": "yayin-tr@4",
      "language": "tr",
      "entries": [
        {
          "id": "T01",
          "variants": [
            "link"
          ],
          "preferred": "bağlantı",
          "reason": "Sentetik örnek: okurla konuşurken Türkçe karşılığı kullanılır.",
          "exceptions": [
            "Link Teknoloji"
          ]
        },
        {
          "id": "T02",
          "variants": [
            "ısıtma işi",
            "ısıtma işleri"
          ],
          "preferred": "ısıtma çalışması",
          "reason": "Sentetik örnek: tek bir ad kullanılır.",
          "exceptions": []
        }
      ]
    },
    "input": {
      "document_revision": "7",
      "language": "tr",
      "title": "Zirve 12 Mayıs’ta başlayacak",
      "body": "Zirve 13 Mayıs’ta başlayacak. Katılım için link paylaşıldı."
    },
    "expected": {
      "document_revision": "7",
      "status": "complete",
      "glossary": "yayin-tr@4",
      "checks": {
        "consistency": {
          "status": "complete",
          "fields": [
            "title",
            "body"
          ]
        },
        "terminology": {
          "status": "complete",
          "fields": [
            "title",
            "body"
          ]
        }
      },
      "findings": [
        {
          "kind": "meaning_conflict",
          "severity": "major",
          "action": "review",
          "spans": [
            {
              "field": "title",
              "start": 6,
              "end": 14,
              "text": "12 Mayıs"
            },
            {
              "field": "body",
              "start": 6,
              "end": 14,
              "text": "13 Mayıs"
            }
          ],
          "replacement": null,
          "reason": "Aynı zirve için iki farklı başlangıç tarihi veriliyor. Kaynağı kontrol edin."
        },
        {
          "kind": "terminology",
          "severity": "minor",
          "action": "suggest",
          "spans": [
            {
              "field": "body",
              "start": 43,
              "end": 47,
              "text": "link"
            }
          ],
          "replacement": "bağlantı",
          "preferred": "bağlantı",
          "reason": "Sentetik örnek: okurla konuşurken Türkçe karşılığı kullanılır.",
          "source": "yayin-tr@4/T01",
          "review_reason": null
        }
      ]
    }
  },
  {
    "case_id": "PRF2-02",
    "glossary": {
      "glossary": "yayin-tr@4",
      "language": "tr",
      "entries": [
        {
          "id": "T01",
          "variants": [
            "link"
          ],
          "preferred": "bağlantı",
          "reason": "Sentetik örnek: okurla konuşurken Türkçe karşılığı kullanılır.",
          "exceptions": [
            "Link Teknoloji"
          ]
        },
        {
          "id": "T02",
          "variants": [
            "ısıtma işi",
            "ısıtma işleri"
          ],
          "preferred": "ısıtma çalışması",
          "reason": "Sentetik örnek: tek bir ad kullanılır.",
          "exceptions": []
        }
      ]
    },
    "input": {
      "document_revision": "8",
      "language": "tr",
      "title": "Zirve 12 Mayıs’ta başlayacak",
      "body": "Zirve 12 Mayıs’ta başlayacak. Katılım için bağlantı paylaşıldı."
    },
    "expected": {
      "document_revision": "8",
      "status": "complete",
      "glossary": "yayin-tr@4",
      "checks": {
        "consistency": {
          "status": "complete",
          "fields": [
            "title",
            "body"
          ]
        },
        "terminology": {
          "status": "complete",
          "fields": [
            "title",
            "body"
          ]
        }
      },
      "findings": []
    }
  }
]
```

## Genişleme adayları

| Yetenek | Girdi | Çıktı | Karar sınırı | Kabul örneği |
|---|---|---|---|---|
| `publishing.headline_options` · Başlık alternatifleri | Onaylı özet ve üslup kılavuzu | Üç başlık ve dayandıkları maddeler | Editör seçer. Yeni vaat eklenmez. | Tahmin, kesin sonuç gibi yazılamaz. |
| `publishing.quote_check` · Alıntı denetimi | Taslak ve zaman kodlu döküm | Konuşmacı, özgün bölüm ve fark | Eşleşmeyen söz atfedilmez. | İki konuşmacının benzer cümleleri karışmamalı. |
| `publishing.duplicate_review` · Benzer içerik incelemesi | Yetkili arşiv sonuçları | Olası aynı olay ve yeni gelişme listesi | Birleştirme editöre aittir. | Yeni bir düzeltme mükerrer diye kaybolmamalı. |
| `publishing.localize` · Yerelleştirme | Onaylı metin ve terim sözlüğü | Çeviri taslağı ve belirsiz terimler | Dil editörü son kontrolü yapar. | Para birimi ve özel ad korunmalı. |

## Başka ekiple çalışma

Pazarlama ekibine yalnızca yayımlanması onaylanmış bölüm aktarılır. Editörün iç notları, ambargolu kaynaklar ve önceki taslaklar bu paketle paylaşılmaz. Yeni bir düzeltme geldiğinde uygulama türev taslakları yeniden incelemeye açar.
