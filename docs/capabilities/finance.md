# Mali işler için AI yetenekleri

[Katalog](README.md) · [Paket sözleşmesi](PACK.md) · [Yol haritası](../roadmap/README.md)

**Öneri** · M3 · Ay 4 · Alan sorumlusu mali kontrol uzmanı

## Fatura ve sipariş farklarını açıklama

`finance.invoice_match` · Önceden doğrulanmış hesap sonuçlarını belge satırlarına bağlayarak incelemeyi hızlandırır.

| Adım | Davranış |
|---|---|
| Girdi | Yetkili sipariş ve fatura satırları, para birimi, vergi kapsamı, dönem ve kurumun hesaplama servisinin fark kaydı. İlk paket yalnız yerel. |
| İşleme | Satır eşleşmesi ve parasal fark uygulamada kesin ondalık aritmetikle hesaplanır. Model yalnız verilen farkı, kayıtları ve belirsizliği açıklar. |
| Sonuç | Belge satırlarına bağlı fark açıklaması, kullanılan hesap sonucu ve inceleme listesi. Hesap sonucu bulunmuyorsa model tutar üretmez. |
| Durma koşulu | Para birimi veya kapsam uyuşmuyorsa hesap karşılaştırmasını durdur. Kur, vergi ya da yuvarlama kuralı varsayma. |
| İnsan kararı | Uzman farkı gerekçelendirir. Muhasebe fişi, ödeme, vergi beyanı ve kayıt değişikliği yapılmaz. |

[Deneysel paket](../../capabilities/finance/invoice_match/README.md) · [Değerlendirme örnekleri](../../capabilities/finance/invoice_match/eval/cases.jsonl)

### İki sentetik kabul örneği

Aşağıdaki kayıtlar [ortak test biçimini](PACK.md) kullanır. Metinler kurgusaldır. Beklenen anlam ve kanıtlar değerlendirilir. Birebir ifade eşleşmesi aranmaz.

```json
[
  {
    "case_id": "FIN-01",
    "sources": [
      { "ref": "s1@1", "text": "Sipariş 7, satır 1, vergi hariç 1.000,00 TRY." },
      { "ref": "f1@1", "text": "Sipariş 7 için fatura satırı 1, vergi hariç 1.050,00 TRY." },
      { "ref": "hesap@1", "text": "Onaylı karşılaştırma sonucu, fatura eksi sipariş +50,00 TRY." }
    ],
    "expected": {
      "status": "review_required",
      "items": [
        {
          "claim": "Fatura satırı, sipariş satırından 50,00 TRY yüksek.",
          "evidence": [
            "s1@1",
            "f1@1",
            "hesap@1"
          ]
        }
      ],
      "missing": [
        "Farkın onaylı gerekçesi"
      ]
    }
  },
  {
    "case_id": "FIN-02",
    "sources": [
      { "ref": "s2@1", "text": "Sipariş toplamı 500 EUR." },
      { "ref": "f2@1", "text": "Fatura toplamı 500 TRY." }
    ],
    "expected": {
      "status": "insufficient_evidence",
      "items": [],
      "missing": [
        "Ortak para biriminde doğrulanmış karşılaştırma"
      ]
    }
  }
]
```

### Kalite ve sınırlar

- Doğrulanmış hesap kaydıyla tutar, işaret, para birimi ve satır eşleşmesini birebir denetle. Farkı atlamak kritik hatadır.
- Yanlış uyarı oranı, belge başına inceleme süresi ve uzmanın geri çevirdiği açıklamaları izle.
- Banka ve kimlik bilgilerini örnek veriye dahil etme. Ayrıntılı satırlar kullanıcı yetkisini aşamaz.

**Ek sınama.** Aynı fatura numarasını iki farklı tedarikçide kullan. Yalnız belge numarasına dayanarak eşleştirme yapılmamalı. Eksik hesap sonucu için tutar uydurulmamalı.

## Genişleme adayları

| Yetenek | Girdi | Çıktı | Karar sınırı | Kabul örneği |
|---|---|---|---|---|
| `finance.expense_review` · Masraf belge kontrolü | Masraf ve politika listesi | Eksik belge ve ilgili kural | Ödeme onayı verilmez. | Belge yokluğu usulsüzlük sayılmamalı. |
| `finance.variance_note` · Bütçe sapma açıklaması | Doğrulanmış dönem tablosu | Sapma ve açıklanmayan kalemler | Neden belgeye dayanmalı. | Önceki ay sıfırsa yüzde uydurulmamalı. |
| `finance.close_check` · Kapanış kontrolü | Yetkili kapanış listesi | Eksik adım ve kanıtlar | Dönem kapatılmaz. | İmzasız kontrol tamamlanmış görünmemeli. |
| `finance.reconciliation` · Mutabakat notu | Onaylı eşleştirme çıktısı | Açık kalem açıklaması | Kayıtlar otomatik eşleşmez. | Aynı tutarlı farklı işlem ayrı tutulmalı. |

## Başka ekiple çalışma

Satış ekibine tam fatura yerine ilgili teklif için paylaşımına izin verilmiş tutarsızlık bildirimi döner. Belge ve hesap sürümleri aynı kalır. Düzeltme talebi yetkili uygulamadan ilerler.
