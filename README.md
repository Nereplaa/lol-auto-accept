# LoL Auto-Accept

League of Legends için otomatik maç kabul, ban ve pick aracı.

---

## Özellikler

- **Otomatik Maç Kabul** — Maç bulununca ayarlanan gecikme süresi kadar bekleyip kabul eder
- **Otomatik Ban** — Şampiyon seç ekranında öncelik listenizdeki şampiyonu otomatik banlar
- **Otomatik Pick** — Şampiyon seç ekranında öncelik listenizdeki şampiyonu otomatik seçer
- **Şampiyon Öncelik Listesi** — Pick ve ban için ayrı öncelik sırası, ikonlu görünüm
- **Gecikme Ayarı** — 0-10 saniye arası ayarlanabilir kabul gecikmesi
- **Sesli Bildirim** — Maç bulununca ses uyarısı
- **Kabul Sayacı** — Kabul edilen maç sayısını gösterir
- **Her Zaman Üstte** — Pencereyi diğer pencerelerin üzerinde tutar

---

## Kurulum

### Python ile Çalıştırma

**Gereksinimler:** Python 3.10+

```bash
pip install -r requirements.txt
python main.py
```

### Hazır .exe (Önerilen)

[Releases](../../releases) sayfasından en son sürümü indirin ve `LoL_AutoAccept.exe` dosyasını çalıştırın.

---

## Kullanım

1. Uygulamayı çalıştırın
2. **Şampiyon Seçimi** sekmesinden pick ve ban öncelik listelerinizi oluşturun
3. **Başlat** butonuna tıklayın
4. League of Legends istemcisini açın — uygulama otomatik bağlanır

---

## Gereksinimler (Python)

```
requests
websockets
psutil
urllib3
Pillow
```

---

## Uyarı

Bu uygulama resmi olmayan LCU (League Client Update) API'sini kullanır.
Riot Games'in üçüncü taraf yazılım politikasına aykırı olabilir.
Kullanım sorumluluğu tamamen kullanıcıya aittir.

## Lisans ve Atıf

Copyright (c) 2026 Alperen Yağmur. **Tüm hakları saklıdır.**

Bu proje açık kaynak değildir. Yazılı izin olmadan kullanılamaz, kopyalanamaz, değiştirilemez, dağıtılamaz veya ticari amaçla kullanılamaz. Ayrıntılar için [LICENSE](LICENSE) dosyasına bakın.

İzin için [GitHub üzerinden](https://github.com/Nereplaa) iletişime geçin. Atıf: Alperen Yağmur, *lol-auto-accept*, https://github.com/Nereplaa/lol-auto-accept
