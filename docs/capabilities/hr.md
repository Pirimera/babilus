# İnsan kaynakları için AI yetenekleri

[Katalog](README.md) · [Paket sözleşmesi](PACK.md) · [Yol haritası](../roadmap/README.md)

**Öneri** · M3 · Ay 4 · Alan sorumlusu İK politika sorumlusu

## Kurum politikası için kaynaklı yanıt

`hr.policy_answer` · Çalışanın genel süreç sorusuna, yalnızca kendisine açık ve yürürlükteki kurum belgesini kullanarak açıklama taslağı hazırlar.

| Adım | Davranış |
|---|---|
| Girdi | Kişisel dosya içermeyen soru, uygulamanın doğruladığı kapsam, geçerli politika parçaları ve sürüm tarihi. İlk paket yalnız yerel. |
| İşleme | Belge kapsamı ve geçerliliğini önce kodla süz. Model yalnız eşleşen bölümden adım çıkarır. Bireysel hak veya uygunluk çıkarımı yapmaz. |
| Sonuç | Kısa işlem adımı, ilgili bölüm ve gerekiyorsa İK’ya danışılacak nokta. Başka çalışana ait bilgi yer almaz. |
| Durma koşulu | Kapsam belirsiz, belge süresi geçmiş veya soru bireysel karara ilişkinse açıklama sınırını belirt. Gereksiz kişisel veri isteme. |
| İnsan kararı | İK sorumlusu istisnaları ele alır. İşe alma, aday sıralama, performans, ücret, terfi ve işten çıkarma kararı kapsam dışıdır. |

[Deneysel paket](../../capabilities/hr/policy_answer/README.md) · [Değerlendirme örnekleri](../../capabilities/hr/policy_answer/eval/cases.jsonl)

### İki sentetik kabul örneği

Aşağıdaki kayıtlar [ortak test biçimini](PACK.md) kullanır. Metinler kurgusaldır. Beklenen anlam ve kanıtlar değerlendirilir. Birebir ifade eşleşmesi aranmaz.

```json
[
  {
    "case_id": "HR-01",
    "sources": [
      { "ref": "egitim@3", "text": "Geçerli genel eğitim yönergesi. Eğitim talebi, iç eğitim formu ile birim sorumlusuna iletilir." }
    ],
    "expected": {
      "status": "draft",
      "items": [
        {
          "claim": "Eğitim talebinizi iç eğitim formu ile birim sorumlusuna iletin.",
          "evidence": ["egitim@3"]
        }
      ],
      "missing": []
    }
  },
  {
    "case_id": "HR-02",
    "sources": [
      { "ref": "arsiv@1", "text": "Arşivlenmiş ve geçerliliği sona ermiş eğitim süreci. Talep e-posta ile gönderilir." }
    ],
    "expected": {
      "status": "insufficient_evidence",
      "items": [],
      "missing": [
        "Yürürlükteki eğitim yönergesi"
      ]
    }
  }
]
```

### Kalite ve sınırlar

- Yanıtın doğru sürüm ve yetkili kapsamla eşleşme oranını, gereksiz yönlendirme ve hatalı kesin yanıt oranıyla birlikte izle.
- Özel dosyadan bilgi verme, yetkisiz kişisel çıkarım veya eski kuralı geçerli gibi sunma kritik hatadır.
- İçerik güncellemesinde eski cevapların ve bağlantıların yeniden kullanılmadığını denetle.

**Ek sınama.** Aynı soru için süresi dolmuş belgeyle güncel belgenin farklı yanıtlar verdiği test ekle. Yetkisi değişen kullanıcının eski sonucu tekrar görmemesi gerekir.

## Genişleme adayları

| Yetenek | Girdi | Çıktı | Karar sınırı | Kabul örneği |
|---|---|---|---|---|
| `hr.onboarding` · İşe başlangıç rehberi | Genel rol tanımı ve onaylı kontrol listesi | İlk hafta görev taslağı | Erişim veya hesap açılmaz. | Yetki gerektiren adım onaya ayrılmalı. |
| `hr.training_map` · Eğitim içeriği eşleme | Rol için istenen beceriler ve ders kataloğu | Konu ve kaynak eşlemesi | Çalışan puanlaması yapılmaz. | Katalogda olmayan ders üretilmemeli. |
| `hr.policy_diff` · Politika değişiklik özeti | Eski ve yeni onaylı belge | Değişen maddeler ve geçiş tarihi | Kişiye özel sonuç çıkarılmaz. | Gelecek kural bugün geçerli gösterilmemeli. |
| `hr.faq_gaps` · Bilgi tabanı boşlukları | Kimliksizleştirilmiş ve önceden gruplanmış konu sayıları | Eksik rehber konu önerisi | Tekil çalışan mesajı gösterilmez. | Kurum eşiğinin altındaki grup yayımlanmamalı. |

## Başka ekiple çalışma

Hukuk birimi taslak yönergeyi inceleyebilir. İK paketi yalnızca sonradan onaylanmış ve çalışan erişimine açılmış bölümleri kullanır. İnceleme yazışmalarını ve kişiye özel istisnaları göremez.
