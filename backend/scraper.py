"""Playwright-based dynamic e-commerce product & variant image scraper."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin, urlparse

from playwright.async_api import Browser, BrowserContext, Locator, Page, Playwright, async_playwright


async def launch_chromium_resilient(pw: Playwright, headless: bool = True) -> Browser:
    """Launch Playwright Chromium, falling back to system Chromium if bundled revision is absent."""
    args = [
        "--disable-blink-features=AutomationControlled",
        "--no-sandbox",
        "--disable-dev-shm-usage",
    ]
    default_exec = pw.chromium.executable_path
    if default_exec and Path(default_exec).exists():
        return await pw.chromium.launch(headless=headless, args=args)

    candidates = [
        os.environ.get("CHROMIUM_PATH"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("google-chrome"),
    ]
    for cand in candidates:
        if cand and Path(cand).exists():
            return await pw.chromium.launch(executable_path=cand, headless=headless, args=args)

    return await pw.chromium.launch(headless=headless, args=args)

from backend.config import ScrapeConfig
from backend.url_utils import (
    deduplicate_image_urls,
    is_relevant_product_image,
    normalize_url,
    select_best_candidate_from_attrs,
)

LogCallback = Callable[[str, str], Awaitable[None] | None]
ProgressCallback = Callable[[int, int, str], Awaitable[None] | None]
RowCallback = Callable[[dict[str, Any]], Awaitable[None] | None]

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def parse_selectors(raw_selector: str) -> list[str]:
    """Split selector config into Playwright-ready CSS or XPath locators."""
    text = (raw_selector or "").strip()
    if not text:
        return []

    # Support explicit XPath or multi-XPath separated by ||
    if "||" in text:
        chunks = [c.strip() for c in text.split("||") if c.strip()]
    elif text.startswith(("//", "(//", "./", "xpath=", "xpath:")):
        chunks = [text]
    else:
        chunks = [c.strip() for c in text.split(",") if c.strip()]

    normalized: list[str] = []
    for chunk in chunks:
        if chunk.startswith("xpath:"):
            normalized.append("xpath=" + chunk[len("xpath:") :].strip())
        elif chunk.startswith(("xpath=", "//", "(//", "./")):
            normalized.append(chunk if chunk.startswith("xpath=") else f"xpath={chunk}")
        else:
            normalized.append(chunk)
    return normalized


@dataclass
class ScrapeResult:
    """Complete output of a scraping run."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    visited_products: int = 0
    pages_crawled: int = 0
    errors: list[str] = field(default_factory=list)


class ProductImageScraper:
    """Async Playwright scraper supporting dynamic lazy-loading, variants, and CSS/XPath."""

    def __init__(
        self,
        config: ScrapeConfig,
        on_log: LogCallback | None = None,
        on_progress: ProgressCallback | None = None,
        on_row: RowCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        self.config = config
        self.on_log = on_log
        self.on_progress = on_progress
        self.on_row = on_row
        self.cancel_event = cancel_event or asyncio.Event()

    async def _log(self, level: str, message: str) -> None:
        if self.on_log:
            res = self.on_log(level, message)
            if asyncio.iscoroutine(res):
                await res

    async def _progress(self, current: int, total: int, stage: str) -> None:
        if self.on_progress:
            res = self.on_progress(current, total, stage)
            if asyncio.iscoroutine(res):
                await res

    async def _emit_row(self, row: dict[str, Any]) -> None:
        if self.on_row:
            res = self.on_row(row)
            if asyncio.iscoroutine(res):
                await res

    def _is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    async def run(self) -> ScrapeResult:
        """Execute the scraping workflow and return extracted rows."""
        result = ScrapeResult()
        pw: Playwright | None = None
        browser: Browser | None = None
        context: BrowserContext | None = None

        await self._log(
            "INFO",
            f"Memulai browser Playwright ({'headless' if self.config.headless else 'non-headless'})...",
        )

        try:
            pw = await async_playwright().start()
            browser = await launch_chromium_resilient(pw, headless=self.config.headless)
            context = await browser.new_context(
                user_agent=USER_AGENT,
                viewport={"width": 1366, "height": 900},
                locale="id-ID",
            )
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            page = await context.new_page()
            page.set_default_timeout(self.config.timeout_ms)

            await self._progress(0, 1, "Membuka URL target")
            await self._log("INFO", f"Navigasi ke {self.config.target_url}")
            await self._goto_resilient(page, self.config.target_url)

            if self._is_cancelled():
                await self._log("WARNING", "Proses dibatalkan oleh pengguna.")
                return result

            await self._dismiss_popups(page)
            await self._auto_scroll(page)

            mode = await self._resolve_page_mode(page)
            await self._log("INFO", f"Mode halaman terdeteksi/dipilih: {mode}")

            if mode == "product":
                await self._progress(0, 1, "Mengekstrak halaman produk tunggal")
                rows = await self._scrape_product_page(page, self.config.target_url)
                result.visited_products = 1 if rows else 0
                result.pages_crawled = 1
                for row in rows:
                    result.rows.append(row)
                    await self._emit_row(row)
                await self._progress(1, 1, "Selesai mengekstrak produk")
            else:
                product_urls, pages_crawled = await self._collect_listing_urls(page)
                result.pages_crawled = pages_crawled
                total = len(product_urls)
                await self._log(
                    "INFO",
                    f"Ditemukan {total} URL produk unik dari {pages_crawled} halaman katalog.",
                )

                if total == 0:
                    await self._log(
                        "WARNING",
                        "Tidak ada link produk ditemukan dengan selector katalog. Mencoba ekstrak halaman ini sebagai halaman produk.",
                    )
                    rows = await self._scrape_product_page(page, self.config.target_url)
                    result.visited_products = 1 if rows else 0
                    for row in rows:
                        result.rows.append(row)
                        await self._emit_row(row)
                else:
                    for idx, prod_url in enumerate(product_urls, start=1):
                        if self._is_cancelled():
                            await self._log("WARNING", "Proses dihentikan sebelum selesai.")
                            break
                        await self._progress(idx - 1, total, f"Memproses produk {idx}/{total}")
                        await self._log("INFO", f"[{idx}/{total}] Membuka produk: {prod_url}")
                        try:
                            await self._goto_resilient(page, prod_url)
                            await self._dismiss_popups(page)
                            await self._auto_scroll(page)
                            rows = await self._scrape_product_page(page, prod_url)
                            result.visited_products += 1
                            for row in rows:
                                result.rows.append(row)
                                await self._emit_row(row)
                        except Exception as exc:
                            err_msg = f"Gagal memproses {prod_url}: {exc}"
                            result.errors.append(err_msg)
                            await self._log("ERROR", err_msg)

                        await self._progress(idx, total, f"Selesai produk {idx}/{total}")
                        if idx < total and self.config.delay_seconds > 0 and not self._is_cancelled():
                            await asyncio.sleep(self.config.delay_seconds)

        except Exception as exc:
            err_msg = f"Kesalahan fatal scraper: {exc}"
            result.errors.append(err_msg)
            await self._log("ERROR", err_msg)
        finally:
            if context:
                await context.close()
            if browser:
                await browser.close()
            if pw:
                await pw.stop()

        return result

    async def _goto_resilient(self, page: Page, url: str) -> None:
        """Navigate to URL and wait gracefully for dynamic rendering."""
        await page.goto(url, wait_until="domcontentloaded", timeout=self.config.timeout_ms)
        try:
            await page.wait_for_load_state("networkidle", timeout=min(8000, self.config.timeout_ms))
        except Exception:
            # Many e-commerce sites keep analytics sockets open; DOM content + short settle is enough
            await asyncio.sleep(0.8)

    async def _dismiss_popups(self, page: Page) -> None:
        """Best-effort dismissal of cookie banners or newsletter modals."""
        close_selectors = [
            "button[aria-label*='Close' i]",
            "button[aria-label*='Tutup' i]",
            "[class*='modal'] button[class*='close' i]",
            "[class*='popup'] button[class*='close' i]",
            "button#onetrust-accept-btn-handler",
        ]
        for sel in close_selectors:
            try:
                loc = page.locator(sel).first
                if await loc.is_visible(timeout=250):
                    await loc.click(timeout=500)
                    await asyncio.sleep(0.2)
            except Exception:
                continue

    async def _auto_scroll(self, page: Page) -> None:
        """Scroll progressively to trigger lazy-loaded images and hydration."""
        try:
            scroll_height = await page.evaluate("() => document.body ? document.body.scrollHeight : 0")
            if not scroll_height:
                return
            steps = min(6, max(2, int(scroll_height // 700) + 1))
            for i in range(1, steps + 1):
                if self._is_cancelled():
                    return
                y = int((scroll_height * i) / steps)
                await page.evaluate(f"window.scrollTo(0, {y})")
                await asyncio.sleep(0.25)
            await page.evaluate("window.scrollTo(0, 0)")
            await asyncio.sleep(0.2)
        except Exception:
            pass

    async def _resolve_page_mode(self, page: Page) -> str:
        """Determine whether the landing URL is a single product or a product listing."""
        if self.config.page_mode in ("product", "listing"):
            return self.config.page_mode

        jsonld = await self._extract_jsonld_product(page)
        if jsonld and jsonld.get("name"):
            return "product"

        # Check if variant options exist alongside product name
        has_variants = await self._count_first_matching(page, self.config.selectors.variant_options) > 0
        link_urls = await self._extract_links_on_page(page)
        if has_variants and len(link_urls) < 6:
            return "product"
        if len(link_urls) >= 3:
            return "listing"
        return "product"

    async def _count_first_matching(self, page: Page, raw_selector: str) -> int:
        for sel in parse_selectors(raw_selector):
            try:
                cnt = await page.locator(sel).count()
                if cnt > 0:
                    return cnt
            except Exception:
                continue
        return 0

    async def _extract_links_on_page(self, page: Page) -> list[str]:
        """Collect unique product URLs from the current catalog/search page."""
        seen: set[str] = set()
        urls: list[str] = []
        base_url = page.url
        base_host = urlparse(base_url).netloc

        for sel in parse_selectors(self.config.selectors.product_links):
            try:
                loc = page.locator(sel)
                count = await loc.count()
                for idx in range(count):
                    href = await loc.nth(idx).get_attribute("href")
                    if not href or href.startswith(("#", "javascript:", "mailto:")):
                        continue
                    abs_url = normalize_url(urljoin(base_url, href))
                    if not abs_url:
                        continue
                    parsed = urlparse(abs_url)
                    if base_host and parsed.netloc and parsed.netloc != base_host:
                        continue
                    if abs_url == normalize_url(base_url):
                        continue
                    if abs_url not in seen:
                        seen.add(abs_url)
                        urls.append(abs_url)
                        if len(urls) >= self.config.max_products:
                            return urls
            except Exception:
                continue
        return urls

    async def _collect_listing_urls(self, page: Page) -> tuple[list[str], int]:
        """Crawl listing pages up to max_pages and max_products."""
        collected: list[str] = []
        seen: set[str] = set()
        pages_crawled = 0

        for page_num in range(1, self.config.max_pages + 1):
            if self._is_cancelled():
                break
            pages_crawled += 1
            await self._log("INFO", f"Memindai halaman katalog ke-{page_num}...")
            page_links = await self._extract_links_on_page(page)
            for link in page_links:
                if link not in seen:
                    seen.add(link)
                    collected.append(link)
                    if len(collected) >= self.config.max_products:
                        return collected, pages_crawled

            if page_num >= self.config.max_pages:
                break

            moved = await self._go_to_next_page(page)
            if not moved:
                break
            if self.config.delay_seconds > 0:
                await asyncio.sleep(self.config.delay_seconds)
            await self._auto_scroll(page)

        return collected, pages_crawled

    async def _go_to_next_page(self, page: Page) -> bool:
        """Click or follow the next pagination control if present."""
        for sel in parse_selectors(self.config.selectors.next_page):
            try:
                loc = page.locator(sel).first
                if await loc.count() == 0 or not await loc.is_visible(timeout=500):
                    continue
                href = await loc.get_attribute("href")
                if href and not href.startswith(("#", "javascript:")):
                    await self._goto_resilient(page, urljoin(page.url, href))
                    return True
                await loc.click(timeout=3000)
                await asyncio.sleep(1.0)
                return True
            except Exception:
                continue
        return False

    async def _scrape_product_page(self, page: Page, product_url: str) -> list[dict[str, Any]]:
        """Extract product name, variant options, and deduplicated high-res image URLs."""
        jsonld = await self._extract_jsonld_product(page)
        product_name = await self._extract_product_name(page, jsonld)
        await self._log("INFO", f"Produk terdeteksi: {product_name}")

        rows: list[dict[str, Any]] = []
        if self.config.scrape_variants:
            variant_rows = await self._scrape_variants_for_product(page, product_name, product_url, jsonld)
            rows.extend(variant_rows)

        if not rows:
            images = await self._extract_images_from_dom(page, product_url)
            if not images and jsonld and jsonld.get("images"):
                images = deduplicate_image_urls(jsonld["images"])
            if not images:
                og_images = await self._extract_og_images(page, product_url)
                images = deduplicate_image_urls(og_images)

            if images:
                rows.append(
                    {
                        "product_name": product_name,
                        "variant": "Default",
                        "product_url": product_url,
                        "image_urls": images,
                    }
                )
            else:
                await self._log("WARNING", f"Tidak ada URL gambar valid ditemukan untuk '{product_name}'.")

        return rows

    async def _extract_product_name(self, page: Page, jsonld: dict[str, Any] | None) -> str:
        """Resolve product title from configured selectors, JSON-LD, or <title>."""
        for sel in parse_selectors(self.config.selectors.product_name):
            try:
                loc = page.locator(sel).first
                if await loc.count() > 0:
                    text = (await loc.inner_text(timeout=1500)).strip()
                    text = re.sub(r"\s+", " ", text)
                    if text:
                        return text
            except Exception:
                continue

        if jsonld and jsonld.get("name"):
            return str(jsonld["name"]).strip()

        try:
            title = (await page.title()).strip()
            if title:
                return title.split("|")[0].strip()
        except Exception:
            pass
        return "Produk Tanpa Nama"

    async def _scrape_variants_for_product(
        self,
        page: Page,
        product_name: str,
        product_url: str,
        jsonld: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Iterate through product variant options (<select> or clickable swatches/buttons)."""
        matched_selector, loc = await self._find_first_variant_locator(page)
        if not loc or not matched_selector:
            return []

        count = await loc.count()
        if count == 0:
            return []

        limit = min(count, self.config.max_variants_per_product)
        rows_by_variant: dict[str, list[str]] = {}
        ordered_variants: list[str] = []

        # Determine if matched elements are <option> inside a <select>
        first_tag = await loc.first.evaluate("el => el.tagName.toLowerCase()")
        if first_tag == "option":
            select_loc = loc.first.locator("xpath=..")
            for idx in range(limit):
                if self._is_cancelled():
                    break
                opt = loc.nth(idx)
                val = await opt.get_attribute("value")
                disabled = await opt.get_attribute("disabled")
                label = re.sub(r"\s+", " ", (await opt.inner_text()).strip())
                low_label = label.lower()
                if (
                    disabled is not None
                    or not label
                    or (val is not None and val.strip() == "")
                    or low_label.startswith(("pilih", "choose", "select", "--"))
                ):
                    continue
                try:
                    if val is not None:
                        await select_loc.select_option(value=val)
                    else:
                        await select_loc.select_option(label=label)
                    await asyncio.sleep(0.45)
                    await self._auto_scroll_images_only(page)
                    imgs = await self._extract_images_from_dom(page, product_url)
                    if not imgs and jsonld and jsonld.get("images"):
                        imgs = deduplicate_image_urls(jsonld["images"])
                    self._merge_variant_row(rows_by_variant, ordered_variants, label, imgs)
                    await self._log("INFO", f"  Varian '{label}': {len(imgs)} gambar unik")
                except Exception as exc:
                    await self._log("WARNING", f"  Gagal memilih varian '{label}': {exc}")
        else:
            for idx in range(limit):
                if self._is_cancelled():
                    break
                item = loc.nth(idx)
                try:
                    if not await item.is_visible(timeout=500):
                        continue
                    is_disabled = await item.evaluate(
                        "el => el.disabled || el.getAttribute('aria-disabled') === 'true' || el.classList.contains('disabled')"
                    )
                    if is_disabled:
                        continue
                    label = await self._read_variant_label(item, idx + 1)
                    await item.scroll_into_view_if_needed(timeout=1500)
                    await item.click(timeout=2500)
                    await asyncio.sleep(0.45)
                    imgs = await self._extract_images_from_dom(page, product_url)
                    if not imgs and jsonld and jsonld.get("images"):
                        imgs = deduplicate_image_urls(jsonld["images"])
                    self._merge_variant_row(rows_by_variant, ordered_variants, label, imgs)
                    await self._log("INFO", f"  Varian '{label}': {len(imgs)} gambar unik")
                except Exception as exc:
                    await self._log("WARNING", f"  Lewati varian #{idx + 1}: {exc}")

        results: list[dict[str, Any]] = []
        for variant_name in ordered_variants:
            imgs = rows_by_variant[variant_name]
            if imgs:
                results.append(
                    {
                        "product_name": product_name,
                        "variant": variant_name,
                        "product_url": product_url,
                        "image_urls": imgs,
                    }
                )
        return results

    def _merge_variant_row(
        self,
        store: dict[str, list[str]],
        order: list[str],
        label: str,
        urls: list[str],
    ) -> None:
        if label not in store:
            store[label] = []
            order.append(label)
        store[label] = deduplicate_image_urls(store[label] + urls)

    async def _find_first_variant_locator(self, page: Page) -> tuple[str | None, Locator | None]:
        for sel in parse_selectors(self.config.selectors.variant_options):
            try:
                loc = page.locator(sel)
                cnt = await loc.count()
                if cnt > 0:
                    return sel, loc
            except Exception:
                continue
        return None, None

    async def _read_variant_label(self, item: Locator, index: int) -> str:
        """Extract clean variant/shade name from attributes or child text."""
        raw = await item.evaluate(
            """el => {
                const attrs = ['data-variant-name', 'data-shade', 'data-name', 'data-value', 'aria-label', 'title'];
                for (const a of attrs) {
                    const v = el.getAttribute(a);
                    if (v && v.trim()) return v.trim();
                }
                const img = el.querySelector('img[alt]');
                if (img && img.alt && img.alt.trim()) return img.alt.trim();
                const txt = (el.innerText || el.textContent || '').trim();
                return txt;
            }"""
        )
        cleaned = re.sub(r"\s+", " ", str(raw or "")).strip()
        return cleaned if cleaned else f"Varian {index}"

    async def _auto_scroll_images_only(self, page: Page) -> None:
        """Small nudge scroll to ensure swapped gallery images trigger loading."""
        try:
            await page.evaluate("window.scrollBy(0, 120); window.scrollBy(0, -120);")
        except Exception:
            pass

    async def _extract_images_from_dom(self, page: Page, base_url: str) -> list[str]:
        """Collect candidate image URLs from matched elements and rank by resolution."""
        raw_candidates: list[str] = []

        for sel in parse_selectors(self.config.selectors.image_elements):
            try:
                loc = page.locator(sel)
                count = await loc.count()
                if count == 0:
                    continue
                entries = await loc.evaluate_all(
                    """els => els.map(el => {
                        const rect = el.getBoundingClientRect();
                        const styleBg = window.getComputedStyle(el).backgroundImage || '';
                        const picture = el.closest('picture');
                        const sourceSrcsets = picture
                            ? Array.from(picture.querySelectorAll('source')).map(s => s.getAttribute('srcset') || s.getAttribute('data-srcset') || '').filter(Boolean)
                            : [];
                        return {
                            tag: el.tagName.toLowerCase(),
                            src: el.getAttribute('src'),
                            dataSrc: el.getAttribute('data-src'),
                            dataLazySrc: el.getAttribute('data-lazy-src'),
                            dataOriginal: el.getAttribute('data-original'),
                            dataZoom: el.getAttribute('data-zoom-image'),
                            dataLarge: el.getAttribute('data-large_image'),
                            dataFull: el.getAttribute('data-full-src'),
                            dataHighRes: el.getAttribute('data-high-res-src'),
                            srcset: el.getAttribute('srcset'),
                            dataSrcset: el.getAttribute('data-srcset'),
                            sourceSrcsets,
                            styleBg,
                            complete: !!el.complete,
                            naturalWidth: el.naturalWidth || 0,
                            naturalHeight: el.naturalHeight || 0,
                            attrWidth: parseInt(el.getAttribute('width') || '0', 10) || 0,
                            attrHeight: parseInt(el.getAttribute('height') || '0', 10) || 0,
                            rectWidth: rect.width || 0,
                            rectHeight: rect.height || 0
                        };
                    })"""
                )
                for entry in entries:
                    has_lazy_or_highres = any(
                        entry.get(k)
                        for k in (
                            "dataZoom",
                            "dataLarge",
                            "dataFull",
                            "dataHighRes",
                            "dataOriginal",
                            "dataLazySrc",
                            "dataSrc",
                            "srcset",
                            "dataSrcset",
                            "sourceSrcsets",
                        )
                    )
                    # Skip explicitly small icons/thumbnails unless lazy/high-res attributes point to the full photo
                    if not has_lazy_or_highres and entry.get("complete") and entry.get("naturalWidth", 0) > 0:
                        if entry["naturalWidth"] < 80 and entry["naturalHeight"] < 80:
                            continue
                    if not has_lazy_or_highres and entry.get("attrWidth", 0) > 0 and entry.get("attrHeight", 0) > 0:
                        if entry["attrWidth"] < 80 and entry["attrHeight"] < 80:
                            continue

                    attrs = {
                        "data-zoom-image": entry.get("dataZoom"),
                        "data-large_image": entry.get("dataLarge"),
                        "data-full-src": entry.get("dataFull"),
                        "data-high-res-src": entry.get("dataHighRes"),
                        "data-original": entry.get("dataOriginal"),
                        "data-lazy-src": entry.get("dataLazySrc"),
                        "data-src": entry.get("dataSrc"),
                        "srcset": entry.get("srcset"),
                        "data-srcset": entry.get("dataSrcset"),
                        "src": entry.get("src"),
                    }
                    # Prefer <picture><source> srcset when present
                    for s_srcset in entry.get("sourceSrcsets", []):
                        attrs["data-srcset"] = s_srcset if not attrs.get("data-srcset") else f"{attrs['data-srcset']}, {s_srcset}"

                    for cand in select_best_candidate_from_attrs(attrs, base_url=base_url):
                        if is_relevant_product_image(cand):
                            raw_candidates.append(cand)
                            break  # pick highest-priority candidate per image element

                    style_bg = entry.get("styleBg", "")
                    if "url(" in style_bg:
                        m = re.search(r'url\(["\']?([^"\')]+)["\']?\)', style_bg)
                        if m:
                            bg_url = normalize_url(m.group(1), base_url=base_url)
                            if is_relevant_product_image(bg_url):
                                raw_candidates.append(bg_url)

                if raw_candidates:
                    break  # Stop falling back to overly broad selectors (like `main img`) when gallery matched
            except Exception:
                continue

        return deduplicate_image_urls(raw_candidates)

    async def _extract_jsonld_product(self, page: Page) -> dict[str, Any] | None:
        """Parse JSON-LD Product structured data if embedded in the page."""
        try:
            scripts = await page.locator("script[type='application/ld+json']").all_inner_texts()
            for raw in scripts:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    data = json.loads(raw)
                except Exception:
                    continue
                found = self._find_product_in_jsonld(data)
                if found:
                    return found
        except Exception:
            pass
        return None

    def _find_product_in_jsonld(self, data: Any) -> dict[str, Any] | None:
        if isinstance(data, list):
            for item in data:
                res = self._find_product_in_jsonld(item)
                if res:
                    return res
        elif isinstance(data, dict):
            item_type = data.get("@type", "")
            if (isinstance(item_type, str) and item_type.lower() == "product") or (
                isinstance(item_type, list) and any(str(t).lower() == "product" for t in item_type)
            ):
                imgs_raw = data.get("image", [])
                if isinstance(imgs_raw, str):
                    imgs = [imgs_raw]
                elif isinstance(imgs_raw, list):
                    imgs = [i["url"] if isinstance(i, dict) and "url" in i else str(i) for i in imgs_raw]
                elif isinstance(imgs_raw, dict) and "url" in imgs_raw:
                    imgs = [str(imgs_raw["url"])]
                else:
                    imgs = []
                return {"name": data.get("name"), "images": imgs}
            if "@graph" in data:
                return self._find_product_in_jsonld(data["@graph"])
        return None

    async def _extract_og_images(self, page: Page, base_url: str) -> list[str]:
        """Fallback extraction from OpenGraph meta image tags."""
        try:
            metas = await page.locator("meta[property='og:image'], meta[name='twitter:image']").evaluate_all(
                "els => els.map(e => e.getAttribute('content')).filter(Boolean)"
            )
            return [normalize_url(m, base_url=base_url) for m in metas if is_relevant_product_image(normalize_url(m, base_url=base_url))]
        except Exception:
            return []
