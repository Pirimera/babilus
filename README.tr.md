# Babilus

[babilus.ai](https://babilus.ai) · [babilus.dev](https://babilus.dev)

Babilus, ekiplerin kendi görevleri üzerinde modelleri karşılaştırmasına, her kiracı için ayrı erişim kuralları belirlemesine ve istemci uygulamasını değiştirmeden sağlayıcı seçmesine imkân veren bir yapay zekâ geçididir.

[İngilizce rehber](README.md) · [Türkçe başlangıç](examples/quickstart/README.md) · [HTTP sözleşmesi](contracts/openapi.yaml)

## İlk deneme

[Çevrimdışı örnekleri](examples/quickstart/README.md) GPU veya sağlayıcı hesabı olmadan inceleyebilirsiniz. Örneklerde sentetik veri kullanılır. Deneysel altı paketten hangi işlemlerin çalıştığını [yetenek kataloğundan](docs/capabilities/README.md) kontrol edin.

## Kurulum

Mevcut kurulumlarda ad değişikliği ortam ayarlarını, geri çağrıları, depolama varsayılanlarını ve sürüm doğrulamayı etkiler. Güncellemeden önce [geçiş kontrol listesini](docs/deployment/namespace.md) inceleyin.

Rust geçidi ve iş tüketicisi aynı çalışma zamanı kütüphanesini kullanır. Model işçileri ve veri kümesi hazırlığı Python ile çalışır. Linux AMD64 ve ARM64 üzerinde bulut sağlayıcısı veya tek bir özel HTTPS modeli seçebilirsiniz. Yerel NVIDIA kurulumu için [donanım koşullarına](deploy/profiles/README.md) bakın.

[İmzalı ilk kurulum](docs/deployment/portable.md#first-run-with-console) Linux sunucuda Git gerektirmeden Console ve durum sayfasını hazırlar. Güvenilir kurulum araçlarını, açık anahtarı ve onaylı sürüm bilgisini paketten bağımsız edinin. Üç sürüm dosyasının bulunduğu dizinde, yeni bir CPU kurulumu için aşağıdaki komutu çalıştırın.

```bash
python3 -I "$HOME/babilus-trust/first_run.py" --profile cpu-cloud "$HOME/babilus-site"
```

Bu komut servisleri başlatmaz. Çıktıdaki başlatma ve kontrol komutlarını izleyin. İlk yönetici hesabını özel bir terminalde oluşturun. Bulut modeli için sağlayıcı anahtarı ve çalışma alanı izni gerekir. Mevcut kurulumlarda [yükseltme adımlarını](docs/deployment/portable.md#upgrade-a-portable-site) kullanın. Kurumun anahtarlarını, kiracı kurallarını ve yedeklerini Git dışında tutun.

## Katkı ve lisans

[Katkı rehberi](CONTRIBUTING.md) ve [güvenlik bildirimleri](SECURITY.md) üzerinden ilerleyin. Babilus [Apache 2.0](LICENSE) lisansıyla dağıtılır. [Üçüncü taraf bileşenlerinin](NOTICE) ve ayrı indirilen modellerin kendi kullanım koşulları geçerlidir.
