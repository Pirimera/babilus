# Babilus

[babilus.ai](https://babilus.ai) · [babilus.dev](https://babilus.dev)

Babilus, ekiplerin kendi görevleri üzerinde modelleri karşılaştırmasına, her kiracı için ayrı erişim kuralları belirlemesine ve istemci uygulamasını değiştirmeden sağlayıcı seçmesine imkân veren bir yapay zekâ geçididir.

[İngilizce rehber](README.md) · [Türkçe başlangıç](examples/quickstart/README.md) · [HTTP sözleşmesi](contracts/openapi.yaml)

## İlk deneme

[Çevrimdışı örnekleri](examples/quickstart/README.md) GPU veya sağlayıcı hesabı olmadan inceleyebilirsiniz. Örneklerde sentetik veri kullanılır. Deneysel altı paketten hangi işlemlerin çalıştığını [yetenek kataloğundan](docs/capabilities/README.md) kontrol edin.

## Kurulum

Mevcut kurulumlarda ad değişikliği ortam ayarlarını, geri çağrıları, depolama varsayılanlarını ve sürüm doğrulamayı etkiler. Güncellemeden önce [geçiş kontrol listesini](docs/deployment/namespace.md) inceleyin.

Rust geçidi ve iş tüketicisi aynı çalışma zamanı kütüphanesini kullanır. Model işçileri ve veri kümesi hazırlığı Python ile çalışır. Linux AMD64 ve ARM64 üzerinde bulut sağlayıcısı veya tek bir özel HTTPS modeli seçebilirsiniz. Yerel NVIDIA kurulumu için [donanım koşullarına](deploy/profiles/README.md) bakın.

[İmzalı kurulumu](docs/deployment/portable.md) operatör başlatır. Her makine aynı sürüm paketini kullanabilir. Kurumun anahtarları, kiracı kuralları ve yedekleri Git dışında tutulur.

## Katkı ve lisans

[Katkı rehberi](CONTRIBUTING.md) ve [güvenlik bildirimleri](SECURITY.md) üzerinden ilerleyin. Babilus [Apache 2.0](LICENSE) lisansıyla dağıtılır. [Üçüncü taraf bileşenlerinin](NOTICE) ve ayrı indirilen modellerin kendi kullanım koşulları geçerlidir.
