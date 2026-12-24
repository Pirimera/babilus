# Deneysel yetenek paketleri

Her klasör bir görev için taşınabilir veri dosyaları içerir. Paketleri kopyalamak bir API açmaz ve çalışma izni vermez. Rust geçidi [`publishing.brief` 0.1.0](../docs/development/capability-api.md#kaynaklı-editoryal-özet), `legal.clauses` 0.1.0 ve [`publishing.proofread` 0.1.0](../docs/development/capability-api.md#metin-içi-tutarlılık-denetimi) ile [0.2.0](../docs/development/capability-api.md#terim-denetimi) paketlerinin sabitlenmiş sürümlerini açık izinle çalıştırır. [Yeni bir paketi çalıştırılabilir yapma](../docs/capabilities/PACK.md#yeni-bir-paketi-çalıştırılabilir-yapma) adımları inceleme gerektirir. Diğer dört paket çevrimdışı incelenebilir.

| Paket | Görev | İnceleyici |
| --- | --- | --- |
| [`publishing.brief`](publishing/brief/README.md) | Kaynak gösteren editoryal özet | editör |
| [`publishing.proofread`](publishing/proofread/README.md) | Metin içindeki çelişkileri konumuyla gösterme | editör |
| [`publishing.proofread` 0.2.0](publishing/proofread-0.2.0/README.md) | Çelişkilere ek olarak kurum sözlüğüyle terim denetimi | editör |
| [`legal.clauses`](legal/clauses/README.md) | Sözleşme yükümlülükleri ve istisnalar | sözleşme inceleyen hukukçu |
| [`finance.invoice_match`](finance/invoice_match/README.md) | Fatura ve sipariş farklarını açıklama | mali kontrol uzmanı |
| [`hr.policy_answer`](hr/policy_answer/README.md) | Kurum politikası için kaynaklı yanıt | İK politika sorumlusu |
| [`sales.follow_up`](sales/follow_up/README.md) | Görüşme sonrası takip taslağı | satış operasyonları sorumlusu |
| [`marketing.claim_check`](marketing/claim_check/README.md) | Kampanya iddialarını kanıtla karşılaştırma | marka ve içerik sorumlusu |

[Çevrimdışı örnek ve katalog doğrulama](../examples/quickstart/README.md) · [Paket biçimi](../docs/capabilities/PACK.md) · [Alan kılavuzları](../docs/capabilities/README.md)

İlk sürümde tüm örnekler yalnız yerel çalışmaya ve insan incelemesine göre tasarlandı. Örnek çıktılar model ölçümü veya uzman onayı sayılmaz. Paket içindeki şemalar bağımsız dağıtım için yereldir.
