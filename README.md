# BIST Hisse Logoları (TradingView)

**Borsa İstanbul (BIST)** hisselerinin logolarını **TradingView** ve/veya
**Google Finance** üzerinden **canlı** olarak çeken bir script.

## Nasıl çalışıyor?

Önce BIST hisse listesi + ticker'lar TradingView **Scanner API**'sinden
(`https://scanner.tradingview.com/turkey/scan`) canlı çekilir. Sonra seçilen
kaynağa göre her hisse için logo indirilir:

**1) TradingView** (varsayılan)
- Logo CDN: `https://s3-symbol-logo.tradingview.com/{logoid}--big.svg`
- `logoid` değeri scanner'dan gelir; URL deseni sabit olduğu için hızlı ve güvenilir.

**2) Google Finance** (`--source google`)
- Şirket sayfası: `https://www.google.com/finance/quote/{TICKER}:IST` (BIST = `IST`)
- Logo URL'leri tahmin edilemediği için sayfa HTML'i çekilip logo görseli
  **kazınarak** (googleusercontent/gstatic host'larından) indirilir.

Script'i her çalıştırdığında liste yeniden çekildiği için **güncel** kalır.

## Kurulum

```bash
pip install -r requirements.txt
```

## Kullanım

```bash
# TradingView'den tüm BIST logolarını indir (logos/ klasörüne)
python fetch_bist_logos.py

# Google Finance'ten indir
python fetch_bist_logos.py --source google

# Her iki kaynaktan
python fetch_bist_logos.py --source both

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

- `logos/THYAO_tv--big.svg` (TradingView), `logos/THYAO_google.png` (Google) ...
- `logos/manifest.json` — her ticker için kaynak URL'leri:

```json
{
  "THYAO": {
    "logoid": "turkish-airlines",
    "description": "TÜRK HAVA YOLLARI",
    "type": "stock",
    "tradingview_logo_big": "https://s3-symbol-logo.tradingview.com/turkish-airlines--big.svg",
    "tradingview_logo": "https://s3-symbol-logo.tradingview.com/turkish-airlines.svg",
    "google_finance_page": "https://www.google.com/finance/quote/THYAO:IST",
    "google_logo": "https://...googleusercontent.com/..."
  }
}
```

> Not: `google_logo` alanı yalnızca `--source google` veya `--source both` ile
> çalıştırıldığında doldurulur.

## "Gerçekten canlı" gömme (indirmeden)

Logoyu hiç indirmeden, doğrudan web sayfanda canlı göstermek istersen
`manifest.json`'daki `logo_url_big` değerini kullanman yeterli:

```html
<img src="https://s3-symbol-logo.tradingview.com/turkish-airlines--big.svg" alt="THYAO">
```

Bu URL'ler TradingView CDN'inden gelir; her zaman günceldir.

## Notlar

- Endpoint'ler resmî/dokümante değil; TradingView veya Google sayfa yapısını
  değiştirirse script güncellenmesi gerekebilir.
- **Google Finance** logoları sayfa HTML'inden kazındığı için TradingView'e göre
  daha kırılgandır. Logo bulunamazsa script "logo_not_found_in_page" raporlar;
  bu durumda `extract_google_logo_url` içindeki host filtresini güncelleyebilirsin.
- Google tarafında çok hızlı/çok sayıda istek rate-limit yiyebilir; `--workers`
  değerini düşük tutmak (örn. 4-6) daha güvenli.
- Sadece kişisel/araştırma amaçlı kullanım. Logolar ilgili şirketlere aittir;
  TradingView ve Google'ın kullanım şartlarına dikkat et.
