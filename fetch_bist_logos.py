#!/usr/bin/env python3
"""
TradingView üzerinden BIST (Borsa İstanbul) hisselerinin logolarını canlı çeker.

Mantık:
  1) TradingView "scanner" API'sinden BIST'teki tüm hisseleri ve her birinin
     `logoid` değerini canlı olarak çeker.
  2) Her hisse için TradingView logo CDN'inden (s3-symbol-logo.tradingview.com)
     logoyu indirir.

Kullanım:
  python fetch_bist_logos.py                  # tüm BIST hisselerinin logolarını indir
  python fetch_bist_logos.py --symbols THYAO GARAN ASELS
  python fetch_bist_logos.py --out logos --size both --workers 16
  python fetch_bist_logos.py --png            # SVG'leri PNG'ye de çevir (cairosvg gerekir)
  python fetch_bist_logos.py --manifest-only  # sadece logoid eşlemesini JSON olarak çıkar
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

SCANNER_URL = "https://scanner.tradingview.com/turkey/scan"
LOGO_BASE = "https://s3-symbol-logo.tradingview.com"

# TradingView API tarayıcı isteği gibi davranınca daha güvenilir cevap veriyor.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
}


def fetch_bist_symbols(session: requests.Session, only: list[str] | None = None) -> list[dict]:
    """BIST hisselerini (name, description, logoid, type) canlı çeker."""
    payload = {
        "filter": [{"left": "type", "operation": "in_range", "right": ["stock", "dr", "fund"]}],
        "options": {"lang": "tr"},
        "markets": ["turkey"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": ["name", "description", "logoid", "type", "subtype"],
        "sort": {"sortBy": "name", "sortOrder": "asc"},
        "range": [0, 5000],
    }
    resp = session.post(SCANNER_URL, json=payload, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    data = resp.json().get("data", [])

    only_set = {s.upper() for s in only} if only else None
    rows = []
    for item in data:
        cols = item.get("d", [])
        if len(cols) < 5:
            continue
        name, description, logoid, type_, subtype = cols[:5]
        # Sadece BIST sembolleri (scanner "s" alanı "BIST:THYAO" biçiminde)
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


def logo_urls(logoid: str, size: str) -> list[tuple[str, str]]:
    """logoid -> [(url, dosya_uzantili_son_eki)] listesi döner."""
    out = []
    if size in ("small", "both"):
        out.append((f"{LOGO_BASE}/{logoid}.svg", ".svg"))
    if size in ("big", "both"):
        out.append((f"{LOGO_BASE}/{logoid}--big.svg", "--big.svg"))
    return out


def download_logo(session: requests.Session, row: dict, out_dir: str, size: str) -> dict:
    ticker = row["ticker"]
    logoid = row["logoid"]
    result = {"ticker": ticker, "logoid": logoid, "files": [], "status": "ok"}

    if not logoid:
        result["status"] = "no_logoid"
        return result

    for url, suffix in logo_urls(logoid, size):
        try:
            r = session.get(url, headers={"User-Agent": HEADERS["User-Agent"]}, timeout=30)
            if r.status_code == 200 and r.content:
                fname = os.path.join(out_dir, f"{ticker}{suffix}")
                with open(fname, "wb") as f:
                    f.write(r.content)
                result["files"].append(fname)
            else:
                result["status"] = f"http_{r.status_code}"
        except requests.RequestException as exc:
            result["status"] = f"error: {exc}"

    if not result["files"] and result["status"] == "ok":
        result["status"] = "not_found"
    return result


def maybe_convert_png(files: list[str]) -> None:
    """İndirilen SVG'leri PNG'ye çevirir (cairosvg kuruluysa)."""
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


def main() -> int:
    parser = argparse.ArgumentParser(description="TradingView'den BIST hisse logolarını canlı çek.")
    parser.add_argument("--out", default="logos", help="Logoların kaydedileceği klasör (varsayılan: logos)")
    parser.add_argument("--symbols", nargs="*", help="Sadece belirli tickerlar (örn: THYAO GARAN)")
    parser.add_argument("--size", choices=["small", "big", "both"], default="big",
                        help="Logo boyutu (varsayılan: big)")
    parser.add_argument("--workers", type=int, default=12, help="Eşzamanlı indirme sayısı")
    parser.add_argument("--png", action="store_true", help="SVG'leri PNG'ye de çevir (cairosvg gerekir)")
    parser.add_argument("--manifest-only", action="store_true",
                        help="Logo indirme, sadece ticker->logoid eşlemesini JSON yaz")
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

    # Manifest (ticker -> logoid + meta) her durumda yazılır.
    manifest = {
        r["ticker"]: {
            "logoid": r["logoid"],
            "description": r["description"],
            "type": r["type"],
            "logo_url_big": f"{LOGO_BASE}/{r['logoid']}--big.svg" if r["logoid"] else None,
            "logo_url": f"{LOGO_BASE}/{r['logoid']}.svg" if r["logoid"] else None,
        }
        for r in rows
    }
    manifest_path = os.path.join(args.out, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"Manifest yazıldı: {manifest_path}")

    if args.manifest_only:
        return 0

    print(f"Logolar indiriliyor -> {args.out}/ ({args.workers} eşzamanlı)")
    ok = miss = fail = 0
    all_files: list[str] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(download_logo, session, r, args.out, args.size): r for r in rows}
        for fut in as_completed(futures):
            res = fut.result()
            if res["files"]:
                ok += 1
                all_files.extend(res["files"])
            elif res["status"] in ("no_logoid", "not_found"):
                miss += 1
            else:
                fail += 1
                print(f"  [!] {res['ticker']}: {res['status']}", file=sys.stderr)

    print(f"\nBitti. İndirilen: {ok}, logosu yok: {miss}, hata: {fail}")

    if args.png and all_files:
        print("SVG -> PNG dönüşümü yapılıyor...")
        maybe_convert_png(all_files)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
