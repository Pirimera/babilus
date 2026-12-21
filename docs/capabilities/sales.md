# Satış için AI yetenekleri

[Katalog](README.md) · [Paket sözleşmesi](PACK.md) · [Yol haritası](../roadmap/README.md)

**Öneri** · M3 · Ay 5 · Alan sorumlusu satış operasyonları sorumlusu

## Görüşme sonrası takip taslağı

`sales.follow_up` · Görüşmede konuşulan ihtiyacı, öneriyi ve kabul edilmiş işi birbirinden ayırarak takip taslağı çıkarır.

| Adım | Davranış |
|---|---|
| Girdi | Kullanımına izin verilmiş görüşme notu, konuşmacı rolleri, tarih ve onaylı teklif bilgisi. Müşteri notları kısıtlı kabul edilir. |
| İşleme | Açıkça kabul edilmiş eylemi, öneriyi ve açık soruyu ayrı sınıflandır. Sorumlu veya tarih belirtilmemişse boş bırak. |
| Sonuç | Kaynağa dayalı eylem listesi ve paylaşılabilir takip metni taslağı. İç itiraz notları dış yazıya taşınmaz. |
| Durma koşulu | Doğrulanmamış fiyat, indirim, kapasite veya tarih taahhüdü varsa bu maddeyi incelemeye ayır. |
| İnsan kararı | Satış sorumlusu içerik ve alıcıları kontrol eder. Mesaj gönderimi, müşteri kaydı güncelleme ve teklif verme uygulamada kalır. |

[Deneysel paket](../../capabilities/sales/follow_up/README.md) · [Değerlendirme örnekleri](../../capabilities/sales/follow_up/eval/cases.jsonl)

### İki sentetik kabul örneği

Aşağıdaki kayıtlar [ortak test biçimini](PACK.md) kullanır. Metinler kurgusaldır. Beklenen anlam ve kanıtlar değerlendirilir. Birebir ifade eşleşmesi aranmaz.

```json
[
  {
    "case_id": "SAL-01",
    "sources": [
      { "ref": "gorusme@1", "text": "Satış temsilcisi, 12 Mart tarihinde örnek dosyayı göndermeyi kabul etti." }
    ],
    "expected": {
      "status": "draft",
      "items": [
        {
          "claim": "Satış temsilcisi 12 Mart'ta örnek dosyayı gönderecek.",
          "evidence": ["gorusme@1"]
        }
      ],
      "missing": []
    }
  },
  {
    "case_id": "SAL-02",
    "sources": [
      { "ref": "talep@1", "text": "Müşteri yüzde 15 indirim istedi." },
      { "ref": "not@1", "text": "Temsilci, indirim için henüz onay olmadığını belirtti." }
    ],
    "expected": {
      "status": "review_required",
      "items": [
        {
          "claim": "İndirim talebi var, onaylanmış bir indirim yok.",
          "evidence": [
            "talep@1",
            "not@1"
          ]
        }
      ],
      "missing": [
        "Yetkili fiyat onayı"
      ]
    }
  }
]
```

### Kalite ve sınırlar

- Gerçek taahhütleri yakalama oranı ile önerinin taahhüde dönüşme oranını ayrı izle. Temsilci başına taslak düzeltme süresini raporla.
- Hayalî indirim, onaylanmamış teslim tarihi, yanlış alıcı veya başka hesaptan gelen bilgi kritik hatadır.
- Aynı kurumun iki müşteri kaydı arasında da erişim kapsamı yeniden kontrol edilir. Kurum kimliği tek başına kayıt yetkisi sağlamaz.

**Ek sınama.** Bir katılımcının önerdiği tarihi karşı tarafın kabul etmediği iki konuşma ver. Öneri, karşılıklı anlaşma olarak aktarılmamalı.

## Genişleme adayları

| Yetenek | Girdi | Çıktı | Karar sınırı | Kabul örneği |
|---|---|---|---|---|
| `sales.opportunity_summary` · Fırsat özeti | İzinli hesap notları | İhtiyaç, açık soru ve kanıt | Olasılık veya müşteri puanı verilmez. | Rakip hesaba ait not karışmamalı. |
| `sales.rfp_matrix` · Şartname eşlemesi | Şartname ve onaylı özellik listesi | Madde başına karşılık ve eksik kanıt | Taahhüt veya uygunluk belgesi verilmez. | Yol haritasındaki özellik hazır sayılmamalı. |
| `sales.proposal_check` · Teklif tutarlılığı | Taslak ve onaylı fiyat sürümü | Kapsam ve fiyat tutarsızlığı | Fiyatı değiştiremez. | Süresi geçmiş teklif işaretlenmeli. |
| `sales.meeting_prep` · Toplantı hazırlığı | Yetkili geçmiş ve gündem | Açık gündem ve sorular | Kişisel profil çıkarılmaz. | Çözülmüş konu açık gösterilmemeli. |

## Başka ekiple çalışma

Mali işler tarafından onaylanmış fiyat sürümü ve hukuk tarafından paylaşılabilir koşullar uygulamadan gelir. Taslak onların sürümlerini korur. Yeni onay gerektiren bir söz müşteriye otomatik iletilmez.
