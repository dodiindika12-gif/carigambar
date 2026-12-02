#!/usr/bin/env python3
"""Standalone CLI runner for E-Commerce Product Image Scraper Studio."""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from datetime import datetime
from pathlib import Path

from backend.config import ScrapeConfig, get_preset
from backend.exporter import export_to_excel
from backend.scraper import ProductImageScraper


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scrape.py",
        description="E-Commerce Product Image Scraper Studio CLI: ekstrak URL gambar produk & varian ke Excel (.xlsx).",
    )
    parser.add_argument(
        "--url",
        default=None,
        help="URL target e-commerce (default mengikuti preset, misal https://www.sociolla.com/).",
    )
    parser.add_argument(
        "--preset",
        default="sociolla",
        choices=["sociolla", "shopify", "woocommerce", "general_ecommerce", "custom"],
        help="Profil preset e-commerce (default: sociolla).",
    )
    parser.add_argument(
        "--page-mode",
        default=None,
        choices=["auto", "product", "listing"],
        help="Paksa mode halaman: auto, product, atau listing.",
    )
    parser.add_argument("--max-pages", type=int, default=2, help="Batas maksimum halaman katalog (default: 2).")
    parser.add_argument("--max-products", type=int, default=10, help="Batas maksimum produk (default: 10).")
    parser.add_argument("--max-variants", type=int, default=20, help="Batas maksimum varian per produk (default: 20).")
    parser.add_argument("--delay", type=float, default=1.5, help="Jeda antar-request dalam detik (default: 1.5).")

    headless_group = parser.add_mutually_exclusive_group()
    headless_group.add_argument("--headless", dest="headless", action="store_true", help="Jalankan headless (default).")
    headless_group.add_argument("--no-headless", dest="headless", action="store_false", help="Tampilkan jendela browser.")
    parser.set_defaults(headless=True)

    parser.add_argument("--no-variants", action="store_true", help="Nonaktifkan iterasi varian/shade.")
    parser.add_argument("--name-selector", default=None, help="Override selector CSS/XPath nama produk.")
    parser.add_argument("--link-selector", default=None, help="Override selector CSS/XPath link produk katalog.")
    parser.add_argument("--variant-container", default=None, help="Override selector CSS/XPath kontainer varian.")
    parser.add_argument("--variant-selector", default=None, help="Override selector CSS/XPath opsi varian.")
    parser.add_argument("--image-selector", default=None, help="Override selector CSS/XPath elemen gambar.")
    parser.add_argument("--next-page-selector", default=None, help="Override selector CSS/XPath tombol next page.")
    parser.add_argument(
        "--output",
        "-o",
        default=None,
        help="Path file output .xlsx (default: exports/cli_<preset>_<timestamp>.xlsx).",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="Tampilkan seluruh log INFO/WARNING/ERROR.")
    return parser


async def run_cli(args: argparse.Namespace) -> int:
    preset = get_preset(args.preset)
    selectors = preset.selectors.model_copy()

    if args.name_selector:
        selectors.product_name = args.name_selector
    if args.link_selector:
        selectors.product_links = args.link_selector
    if args.variant_container:
        selectors.variant_container = args.variant_container
    if args.variant_selector:
        selectors.variant_options = args.variant_selector
    if args.image_selector:
        selectors.image_elements = args.image_selector
    if args.next_page_selector:
        selectors.next_page = args.next_page_selector

    config = ScrapeConfig(
        target_url=args.url or preset.default_url,
        preset_id=preset.id,
        page_mode=args.page_mode or preset.page_mode,
        selectors=selectors,
        max_pages=args.max_pages,
        max_products=args.max_products,
        max_variants_per_product=args.max_variants,
        delay_seconds=args.delay,
        headless=args.headless,
        scrape_variants=not args.no_variants,
    )

    logs: list[dict[str, str]] = []
    started_at = datetime.now().isoformat(timespec="seconds")
    t0 = time.monotonic()

    def on_log(level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        logs.append({"timestamp": ts, "level": level, "message": message})
        if args.verbose or level in ("WARNING", "ERROR"):
            print(f"[{ts}] [{level}] {message}", flush=True)

    print(f"Memulai scraping: {config.target_url} (preset={config.preset_id}, mode={config.page_mode})")
    scraper = ProductImageScraper(config=config, on_log=on_log)
    result = await scraper.run()
    duration = round(time.monotonic() - t0, 2)
    finished_at = datetime.now().isoformat(timespec="seconds")

    timestamp_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = Path(args.output) if args.output else Path("exports") / f"cli_{config.preset_id}_{timestamp_tag}.xlsx"

    export_to_excel(
        output_path=out_path,
        rows=result.rows,
        metadata={
            "target_url": config.target_url,
            "preset_id": config.preset_id,
            "page_mode": config.page_mode,
            "headless": config.headless,
            "status": "completed" if result.rows else ("failed" if result.errors else "completed"),
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_seconds": duration,
        },
        logs=logs,
    )

    print(f"Selesai dalam {duration}s | Baris: {len(result.rows)} | Produk dikunjungi: {result.visited_products}")
    print(f"File Excel tersimpan di: {out_path.resolve()}")
    return 0 if (result.rows or not result.errors) else 1


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return asyncio.run(run_cli(args))


if __name__ == "__main__":
    sys.exit(main())
