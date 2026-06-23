#!/usr/bin/env python3
"""
BIST (Borsa İstanbul) hisselerinin logolarını canlı çeker.
Kaynaklar: TradingView ve/veya Google Finance.

Mantık:
  1) BIST hisse listesi + ticker'lar TradingView "scanner" API'sinden canlı çekilir.
  2) Seçilen kaynağa göre her hisse için logo indirilir:
       - tradingview: s3-symbol-logo.tradingview.com/{logoid}--big.svg
       - google:      google.com/finance/quote/{TICKER}:IST sayfasından logo URL'si
                      kazınıp indirilir.

Kullanım:
  python fetch_bist_logos.py                          # TradingView, tüm BIST
  python fetch_bist_logos.py --source google          # Google Finance
  python fetch_bist_logos.py --source both            # her ikisi
  python fetch_bist_logos.py --symbols THYAO GARAN ASELS
  python fetch_bist_logos.py --out logos --size both --workers 16
  python fetch_bist_logos.py --png                    # SVG'leri PNG'ye çevir (cairosvg)
  python fetch_bist_logos.py --manifest-only          # sadece eşleme JSON'u
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

SCANNER_URL = "https://scanner.tradingview.com/turkey/scan"
TV_LOGO_BASE = "https://s3-symbol-logo.tradingview.com"
GOOGLE_QUOTE_URL = "https://www.google.com/finance/quote/{ticker}:{exchange}"
# Google Finance'te Borsa İstanbul'un borsa kodu "IST".
GOOGLE_EXCHANGE = "IST"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

SCANNER_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
}

BROWSER_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "tr,en;q=0.9",
}


# --------------------------------------------------------------------------- #
# BIST sembol listesi (TradingView scanner)
# --------------------------------------------------------------------------- #
def fetch_bist_symbols(session: requests.Session, only: list[str] | None = None) -> list[dict]:
    """BIST hisselerini (ticker, description, logoid, type) canlı çeker."""
    payload = {
        "filter": [{"left": "type", "operation": "in_range", "right": ["stock", "dr", "fund"]}],
        "options": {"lang": "tr"},
        "markets": ["turkey"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": ["name", "description", "logoid", "type", "subtype"],
        "sort": {"sortBy": "name", "sortOrder": "asc"},
        "range": [0, 5000],
    }
    resp = session.post(SCANNER_URL, json=payload, headers=SCANNER_HEADERS, timeout=30)
    resp.raise_for_status()
    data = resp.json().get("data", [])

    only_set = {s.upper() for s in only} if only else None
    rows = []
    for item in data:
        cols = item.get("d", [])
        if len(cols) < 5:
            continue
        name, description, logoid, type_, subtype = cols[:5]
        sym = item.get("s", "")
        if not sym.startswith("BIST:"):
            continue
        if only_set and name.upper() not in only_set:
            continue
        rows.append(
            {
                "ticker": name,
                "exchange_symbol": sym,
                "description": description,
                "logoid": logoid or "",
                "type": type_,
                "subtype": subtype,
            }
        )
    return rows


# --------------------------------------------------------------------------- #
# TradingView logo indirme
# --------------------------------------------------------------------------- #
def tv_logo_urls(logoid: str, size: str) -> list[tuple[str, str]]:
    out = []
    if size in ("small", "both"):
        out.append((f"{TV_LOGO_BASE}/{logoid}.svg", "_tv.svg"))
    if size in ("big", "both"):
        out.append((f"{TV_LOGO_BASE}/{logoid}--big.svg", "_tv--big.svg"))
    return out


def download_tradingview(session: requests.Session, row: dict, out_dir: str, size: str) -> dict:
    ticker, logoid = row["ticker"], row["logoid"]
    res = {"ticker": ticker, "source": "tradingview", "files": [], "url": None, "status": "ok"}
    if not logoid:
        res["status"] = "no_logoid"
        return res
    for url, suffix in tv_logo_urls(logoid, size):
        try:
            r = session.get(url, headers={"User-Agent": UA}, timeout=30)
            if r.status_code == 200 and r.content:
                fname = os.path.join(out_dir, f"{ticker}{suffix}")
                with open(fname, "wb") as f:
                    f.write(r.content)
                res["files"].append(fname)
                res["url"] = url
            else:
                res["status"] = f"http_{r.status_code}"
        except requests.RequestException as exc:
            res["status"] = f"error: {exc}"
    if not res["files"] and res["status"] == "ok":
        res["status"] = "not_found"
    return res


# --------------------------------------------------------------------------- #
# Google Finance logo indirme (sayfa HTML'inden kazıma)
# --------------------------------------------------------------------------- #
# Google Finance logo URL'leri tahmin edilemez/hash'li olduğu için ticker
# sayfasının HTML'inden çıkarıyoruz. Logolar genelde googleusercontent /
# gstatic / ggpht host'larından gelir.
_IMG_SRC_RE = re.compile(r'<img[^>]+src="([^"]+)"', re.IGNORECASE)
_LOGO_HOST_RE = re.compile(
    r"(googleusercontent\.com|gstatic\.com|ggpht\.com)", re.IGNORECASE
)
# Bayrak/ikon gibi logo olmayan görselleri ele
_SKIP_RE = re.compile(r"(flag|favicon|sprite|gstatic\.com/images/branding)", re.IGNORECASE)


def extract_google_logo_url(html: str) -> str | None:
    candidates = []
    for src in _IMG_SRC_RE.findall(html):
        if src.startswith("//"):
            src = "https:" + src
        if not src.startswith("http"):
            continue
        if _SKIP_RE.search(src):
            continue
        if _LOGO_HOST_RE.search(src):
            candidates.append(src)
    return candidates[0] if candidates else None


def _ext_from_url(url: str, content_type: str = "") -> str:
    for ext in (".svg", ".png", ".jpg", ".jpeg", ".webp"):
        if ext in url.lower():
            return ".jpg" if ext == ".jpeg" else ext
    if "svg" in content_type:
        return ".svg"
    if "png" in content_type:
        return ".png"
    if "webp" in content_type:
        return ".webp"
    return ".jpg" if "jpeg" in content_type or "jpg" in content_type else ".png"


def download_google(session: requests.Session, row: dict, out_dir: str) -> dict:
    ticker = row["ticker"]
    res = {"ticker": ticker, "source": "google", "files": [], "url": None, "status": "ok"}
    page_url = GOOGLE_QUOTE_URL.format(ticker=ticker, exchange=GOOGLE_EXCHANGE)
    try:
        page = session.get(page_url, headers=BROWSER_HEADERS, timeout=30)
        if page.status_code != 200:
            res["status"] = f"page_http_{page.status_code}"
            return res
        logo_url = extract_google_logo_url(page.text)
        if not logo_url:
            res["status"] = "logo_not_found_in_page"
            return res
        res["url"] = logo_url
        img = session.get(logo_url, headers={"User-Agent": UA}, timeout=30)
        if img.status_code == 200 and img.content:
            ext = _ext_from_url(logo_url, img.headers.get("Content-Type", ""))
            fname = os.path.join(out_dir, f"{ticker}_google{ext}")
            with open(fname, "wb") as f:
                f.write(img.content)
            res["files"].append(fname)
        else:
            res["status"] = f"img_http_{img.status_code}"
    except requests.RequestException as exc:
        res["status"] = f"error: {exc}"
    return res


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def maybe_convert_png(files: list[str]) -> None:
    try:
        import cairosvg
    except ImportError:
        print("  [uyarı] PNG dönüşümü için 'pip install cairosvg' gerekli, atlanıyor.", file=sys.stderr)
        return
    for svg in files:
        if not svg.endswith(".svg"):
            continue
        png = svg[:-4] + ".png"
        try:
            cairosvg.svg2png(url=svg, write_to=png, output_width=256, output_height=256)
        except Exception as exc:  # noqa: BLE001
            print(f"  [uyarı] PNG dönüşümü başarısız {svg}: {exc}", file=sys.stderr)


def run_source(source, label, rows, out_dir, workers, downloader):
    print(f"\n[{label}] logolar indiriliyor -> {out_dir}/ ({workers} eşzamanlı)")
    ok = miss = fail = 0
    files: list[str] = []
    per_ticker: dict[str, str | None] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(downloader, r): r for r in rows}
        for fut in as_completed(futures):
            res = fut.result()
            per_ticker[res["ticker"]] = res.get("url")
            if res["files"]:
                ok += 1
                files.extend(res["files"])
            elif res["status"] in ("no_logoid", "not_found", "logo_not_found_in_page"):
                miss += 1
            else:
                fail += 1
                print(f"  [!] {res['ticker']}: {res['status']}", file=sys.stderr)
    print(f"[{label}] bitti. indirilen: {ok}, logosu yok: {miss}, hata: {fail}")
    return files, per_ticker


# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser(description="BIST hisse logolarını canlı çek (TradingView / Google Finance).")
    parser.add_argument("--source", choices=["tradingview", "google", "both"], default="tradingview",
                        help="Logo kaynağı (varsayılan: tradingview)")
    parser.add_argument("--out", default="logos", help="Çıktı klasörü (varsayılan: logos)")
    parser.add_argument("--symbols", nargs="*", help="Sadece belirli tickerlar (örn: THYAO GARAN)")
    parser.add_argument("--size", choices=["small", "big", "both"], default="big",
                        help="TradingView logo boyutu (varsayılan: big)")
    parser.add_argument("--workers", type=int, default=12, help="Eşzamanlı indirme sayısı")
    parser.add_argument("--png", action="store_true", help="SVG'leri PNG'ye de çevir (cairosvg gerekir)")
    parser.add_argument("--manifest-only", action="store_true", help="İndirme, sadece eşleme JSON'u yaz")
    args = parser.parse_args()

    session = requests.Session()

    print("BIST hisse listesi TradingView'den çekiliyor...")
    try:
        rows = fetch_bist_symbols(session, args.symbols)
    except requests.RequestException as exc:
        print(f"[hata] Hisse listesi çekilemedi: {exc}", file=sys.stderr)
        return 1

    print(f"{len(rows)} sembol bulundu.")
    if not rows:
        return 1

    os.makedirs(args.out, exist_ok=True)

    manifest = {
        r["ticker"]: {
            "logoid": r["logoid"],
            "description": r["description"],
            "type": r["type"],
            "tradingview_logo_big": f"{TV_LOGO_BASE}/{r['logoid']}--big.svg" if r["logoid"] else None,
            "tradingview_logo": f"{TV_LOGO_BASE}/{r['logoid']}.svg" if r["logoid"] else None,
            "google_finance_page": GOOGLE_QUOTE_URL.format(ticker=r["ticker"], exchange=GOOGLE_EXCHANGE),
            "google_logo": None,  # google kaynağı çalışınca doldurulur
        }
        for r in rows
    }

    if not args.manifest_only:
        all_svgs: list[str] = []
        if args.source in ("tradingview", "both"):
            files, _ = run_source(
                "tradingview", "TradingView", rows, args.out, args.workers,
                lambda r: download_tradingview(session, r, args.out, args.size),
            )
            all_svgs.extend(f for f in files if f.endswith(".svg"))
        if args.source in ("google", "both"):
            _, urls = run_source(
                "google", "Google Finance", rows, args.out, max(args.workers // 2, 4),
                lambda r: download_google(session, r, args.out),
            )
            for ticker, url in urls.items():
                if ticker in manifest:
                    manifest[ticker]["google_logo"] = url

        if args.png and all_svgs:
            print("\nSVG -> PNG dönüşümü yapılıyor...")
            maybe_convert_png(all_svgs)

    manifest_path = os.path.join(args.out, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"\nManifest yazıldı: {manifest_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
