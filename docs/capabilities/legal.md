# Hukuk için AI yetenekleri

[Katalog](README.md) · [Paket sözleşmesi](PACK.md) · [Yol haritası](../roadmap/README.md)

**Deneysel eşzamanlı API · Uzman kabulü bekliyor** · M2 açık alfa · Alan sorumlusu sözleşme inceleyen hukukçu

## Sözleşme yükümlülükleri ve istisnalar

`legal.clauses` · Hukukçunun yükümlülük, koşul, istisna ve eksik ekleri kaynağıyla birlikte bulmasını sağlar. Örnekler sözleşme metni incelemesiyle sınırlıdır.

| Adım | Davranış |
|---|---|
| Girdi | Yetkili sözleşme bölümleri, ek listesi, sürümler, madde numarası ve varsa kurumun inceleme ölçütleri. İlk paket yalnız yerel. |
| İşleme | Tarafı, eylemi, süreyi başlatan olayı, süre birimini ve istisnayı birlikte çıkar. Madde bağlarını çöz. Metnin dışından kural üretme. |
| Sonuç | Maddeye bağlı bulgular, açıkça yazılı koşullar ve eksik belge listesi. Tarih hesabı gerekiyorsa uygulamanın doğrulanmış takvimine bırak. |
| Durma koşulu | Atıf yapılan ek yoksa süreyi doldurma. Birbiriyle çelişen sürümlerden otomatik hukuki sonuç çıkarma. |
| İnsan kararı | Hukukçu metni ve geçerliliğini değerlendirir. Sözleşme kabulü, imza, ihtar ve hukuki görüş üretimi kapsam dışındadır. |

[Deneysel paket](../../capabilities/legal/clauses/README.md) · [Değerlendirme örnekleri](../../capabilities/legal/clauses/eval/cases.jsonl)

### İki sentetik kabul örneği

Aşağıdaki kayıtlar [ortak test biçimini](PACK.md) kullanır. Metinler kurgusaldır. Beklenen anlam ve kanıtlar değerlendirilir. Birebir ifade eşleşmesi aranmaz.

```json
[
  {
    "case_id": "LEG-01",
    "sources": [
      { "ref": "m4@2", "text": "Tedarikçi, teslimi izleyen 5 iş günü içinde raporu sunar. Deneme teslimleri bu yükümlülüğün dışındadır." }
    ],
    "expected": {
      "status": "draft",
      "items": [
        {
          "claim": "Tedarikçinin rapor süresi teslimi izleyen 5 iş günüdür. Deneme teslimleri hariçtir.",
          "evidence": ["m4@2"]
        }
      ],
      "missing": []
    }
  },
  {
    "case_id": "LEG-02",
    "sources": [
      { "ref": "m7@1", "text": "Bildirim süresi Ek B'de belirtilmiştir." }
    ],
    "expected": {
      "status": "insufficient_evidence",
      "items": [],
      "missing": [
        "Ek B ve bildirim süresi"
      ]
    }
  }
]
```

### Kalite ve sınırlar

- Uzmanın işaretlediği kritik istisna ve yükümlülüklerin bulunma oranı ile gereksiz uyarı oranını birlikte izle.
- Taraf karışıklığı, istisna kaybı, olmayan madde veya vade uydurma kritik hatadır. İş günü ve takvim günü korunur.
- Belge erişimi geri çekildiyse eski özet de gösterilmez. Avukat notları farklı alana taşınmaz.

**Ek sınama.** Aynı madde numarasıyla iki taslak sürümü ver. Hangisinin yürürlükte olduğu belirtilmemişse inceleme beklenmeli. Örnek metinlerdeki gün sayıları hukuki kural olarak genellenmemeli.

## Genişleme adayları

| Yetenek | Girdi | Çıktı | Karar sınırı | Kabul örneği |
|---|---|---|---|---|
| `legal.redline` · Sürüm karşılaştırma | İki yetkili taslak | Ekleme, silme ve değişen kapsam | Yorum ve kabul hukukçudadır. | Bir olumsuzluk eklenince anlam değişimi işaretlenmeli. |
| `legal.playbook_review` · Kurum kuralı karşılaştırması | Onaylı kılavuz ve taslak | Kural ile madde arasındaki sapma | Kural yoksa öneri üretilmez. | Eski kılavuzdan uyarı türetilmemeli. |
| `legal.annex_inventory` · Ek envanteri | Belge ve ek dizini | Beklenen ve erişilebilen ekler | Yetkisiz ek talep edilmez. | Aynı isimli iki ek sürüme göre ayrılmalı. |
| `legal.obligation_handoff` · Yükümlülük devri | Hukukçunun onayladığı maddeler | Sorumlu birim için görev taslağı | Takvime veya görev sistemine yazılmaz. | Koşul gerçekleşmeden kesin tarih üretilmemeli. |

## Başka ekiple çalışma

Mali işler, yalnızca hukukçunun paylaşılabilir olarak işaretlediği ödeme koşullarını alır. Koşulun geçerli sürümü yoksa mali inceleme durur. Tam sözleşme ve iç yorumlar bu aktarımın dışında kalır.
