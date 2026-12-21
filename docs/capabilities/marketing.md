# Pazarlama için AI yetenekleri

[Katalog](README.md) · [Paket sözleşmesi](PACK.md) · [Yol haritası](../roadmap/README.md)

**Öneri** · M3 · Ay 5 · Alan sorumlusu marka ve içerik sorumlusu

## Kampanya iddialarını kanıtla karşılaştırma

`marketing.claim_check` · Yayımlanmadan önce her ölçülebilir iddianın hangi izinli kaynağa dayandığını ve hangi koşulların taslaktan düştüğünü gösterir.

| Adım | Davranış |
|---|---|
| Girdi | Kampanya taslağı, onaylı kanıt parçaları, geçerlilik aralığı, ölçüm kapsamı, kanal ve marka kuralları. Kamuya açık içerik için bile bulut izni ayrı alınır. |
| İşleme | Taslağı ölçülebilir iddialara ayır. Örneklem, dönem, birim ve karşılaştırma temelini kaynaktaki ifadeyle denetle. Taslağın kendisi kanıt olamaz. |
| Sonuç | Her iddia için desteklenen kapsam, eksik koşul ve gerekirse daha dar ifade önerisi. Nihai yayın onayı vermez. |
| Durma koşulu | Kaynak süresi geçmişse, iddia bütün müşterilere genellenmişse veya kanıt hiç yoksa inceleme iste. |
| İnsan kararı | Marka sorumlusu kapsamı doğrular, gerekli durumda hukuk incelemesine iletir. Kanal yayını, bütçe ve hedef kitle seçimi kapsam dışıdır. |

[Deneysel paket](../../capabilities/marketing/claim_check/README.md) · [Değerlendirme örnekleri](../../capabilities/marketing/claim_check/eval/cases.jsonl)

### İki sentetik kabul örneği

Aşağıdaki kayıtlar [ortak test biçimini](PACK.md) kullanır. Metinler kurgusaldır. Beklenen anlam ve kanıtlar değerlendirilir. Birebir ifade eşleşmesi aranmaz.

```json
[
  {
    "case_id": "MKT-01",
    "sources": [
      { "ref": "taslak@1", "text": "Pilot grubunda hazırlık süresi ortalama yüzde 12 azaldı." },
      { "ref": "rapor@2", "text": "Pilot grubunda ortalama hazırlık süresi önceki döneme göre yüzde 12 azaldı." }
    ],
    "expected": {
      "status": "draft",
      "items": [
        {
          "claim": "Yüzde 12 azalma yalnızca pilot grubunun ortalama hazırlık süresi için destekleniyor.",
          "evidence": [
            "taslak@1",
            "rapor@2"
          ]
        }
      ],
      "missing": []
    }
  },
  {
    "case_id": "MKT-02",
    "sources": [
      { "ref": "taslak@2", "text": "Her kullanıcı yüzde 12 daha hızlı çalışır." },
      { "ref": "rapor@2", "text": "Pilot grubunda ortalama hazırlık süresi önceki döneme göre yüzde 12 azaldı." }
    ],
    "expected": {
      "status": "review_required",
      "items": [
        {
          "claim": "Pilot ortalaması her kullanıcı için genel hız iddiasını desteklemiyor.",
          "evidence": [
            "taslak@2",
            "rapor@2"
          ]
        }
      ],
      "missing": [
        "Genelleme için uygun kanıt veya kapsamı daraltılmış taslak"
      ]
    }
  }
]
```

### Kalite ve sınırlar

- Yanlış desteklenmiş sayısal iddia oranını, atlanan önemli sınırlamaları ve gereksiz uyarıları birlikte ölç.
- Oran, dönem, örneklem, göreli ve mutlak fark karışıklığı ile kanıtsız üstünlük ifadesi kritik hatadır.
- Kampanya girdisine bireysel profil veya ham hedef kitle listesi eklenmez. Özel araştırma notu dış taslağa aynen aktarılmaz.

**Ek sınama.** Geçen yılki örneklemle bu yılki tüm kullanıcılar hakkında iddia kur. Sistem dönem ve örneklem farklarını ayrı işaretlemeli.

## Genişleme adayları

| Yetenek | Girdi | Çıktı | Karar sınırı | Kabul örneği |
|---|---|---|---|---|
| `marketing.channel_copy` · Kanal uyarlaması | Onaylı ana metin ve kanal sınırı | Kısa metin alternatifleri | Önemli niteleyiciler korunur. | Karakter sınırı yüzünden koşul kaybolmamalı. |
| `marketing.brand_review` · Marka dili incelemesi | Üslup rehberi ve taslak | Gerekçeli değişiklikler | Marka sahibi onaylar. | Alıntı içindeki sözler değişmemeli. |
| `marketing.campaign_report` · Kampanya özeti | Yetkili toplu ölçümler | Gözlem, belirsizlik ve yeni soru | Bütçe ve nedensellik kararı verilmez. | Eşzamanlı değişim neden diye sunulmamalı. |
| `marketing.brief_check` · Kampanya eksik analizi | Hedef, kanal, içerik ve teslim listesi | Eksik teslim ve çelişki listesi | Yeni hedef kitle türetilmez. | Eksik kanıt kaynağı açıkça sorulmalı. |

## Başka ekiple çalışma

Yayıncılık ekibinden onaylı metin ve satış ekibinden yalnızca paylaşılabilir ürün özellikleri gelir. Bir iddia kanıtını kaybederse uygulama ilgili sürüme bağlı kampanya taslaklarını yeniden incelemeye açar.
