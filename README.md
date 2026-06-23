# BIST Hisse Logoları (TradingView)

TradingView üzerinden **Borsa İstanbul (BIST)** hisselerinin logolarını **canlı**
olarak çeken bir script.

## Nasıl çalışıyor?

TradingView'in iki public uç noktasını kullanıyoruz:

1. **Scanner API** — `https://scanner.tradingview.com/turkey/scan`
   BIST'teki tüm hisseleri ve her birinin `logoid` değerini canlı döner.
2. **Logo CDN** — `https://s3-symbol-logo.tradingview.com/{logoid}--big.svg`
   `logoid` değerinden gerçek logo dosyasını verir.

Yani önce hisse listesi + `logoid` canlı çekilir, sonra her logo indirilir.
Script'i her çalıştırdığında liste yeniden çekildiği için **güncel** kalır.

## Kurulum

```bash
pip install -r requirements.txt
```

## Kullanım

```bash
# Tüm BIST hisselerinin logolarını indir (logos/ klasörüne)
python fetch_bist_logos.py

# Sadece belirli hisseler
python fetch_bist_logos.py --symbols THYAO GARAN ASELS

# Çıktı klasörü ve boyut seçimi (small | big | both)
python fetch_bist_logos.py --out cikti --size both --workers 16

# SVG'leri PNG'ye de çevir (cairosvg gerekir)
pip install cairosvg
python fetch_bist_logos.py --png

# Logoyu indirme, sadece ticker -> logoid eşlemesini JSON yaz
python fetch_bist_logos.py --manifest-only
```

## Çıktı

- `logos/THYAO--big.svg`, `logos/GARAN--big.svg` ... (logo dosyaları)
- `logos/manifest.json` — her ticker için `logoid`, açıklama ve doğrudan logo URL'leri:

```json
{
  "THYAO": {
    "logoid": "turkish-airlines",
    "description": "TÜRK HAVA YOLLARI",
    "type": "stock",
    "logo_url_big": "https://s3-symbol-logo.tradingview.com/turkish-airlines--big.svg",
    "logo_url": "https://s3-symbol-logo.tradingview.com/turkish-airlines.svg"
  }
}
```

## "Gerçekten canlı" gömme (indirmeden)

Logoyu hiç indirmeden, doğrudan web sayfanda canlı göstermek istersen
`manifest.json`'daki `logo_url_big` değerini kullanman yeterli:

```html
<img src="https://s3-symbol-logo.tradingview.com/turkish-airlines--big.svg" alt="THYAO">
```

Bu URL'ler TradingView CDN'inden gelir; her zaman günceldir.

## Notlar

- Endpoint'ler resmî/dokümante değil; TradingView değişiklik yaparsa script
  güncellenmesi gerekebilir.
- Sadece kişisel/araştırma amaçlı kullanım. Logolar ilgili şirketlere aittir;
  TradingView'in kullanım şartlarına dikkat et.
