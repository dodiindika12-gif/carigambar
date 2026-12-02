"""Multi-source Playwright scraper engine for Beauty Catalog HD Cover Updater."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin, urlparse

import httpx
from playwright.async_api import BrowserContext, Page, async_playwright

from backend.config import CatalogItemInput, CatalogJobConfig, SourceConfig
from backend.image_tools import DEFAULT_USER_AGENT, probe_remote_image_dimensions, probe_remote_image_info
from backend.query_cleaner import clean_product_query
from backend.scraper import USER_AGENT, launch_chromium_resilient, parse_selectors
from backend.url_utils import (
    deduplicate_image_urls,
    is_relevant_product_image,
    normalize_url,
    score_packshot_candidate,
    select_best_candidate_from_attrs,
)

LogCallback = Callable[[str, str], Awaitable[None] | None]
ProgressCallback = Callable[[int, int, str], Awaitable[None] | None]
ItemCallback = Callable[[dict[str, Any]], Awaitable[None] | None]


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) >= 2}


def _rank_product_links(
    links_with_text: list[tuple[str, str]],
    query: str,
) -> list[str]:
    """Rank search result product links by token overlap with the search query."""
    q_tokens = _tokenize(query)
    scored: list[tuple[float, int, str]] = []
    for idx, (url, label) in enumerate(links_with_text):
        haystack_tokens = _tokenize(f"{label} {url}")
        overlap = len(q_tokens & haystack_tokens)
        # Penalize obvious category/blog/brand landing links
        low_url = url.lower()
        penalty = 0.0
        if any(
            seg in low_url
            for seg in (
                "/brand/",
                "/category/",
                "/categories/",
                "/collection/",
                "/blog/",
                "/article/",
                "/journal/",
                "/promo/",
                "/voucher/",
                "/help",
                "/faq",
                "/cart",
                "/login",
            )
        ):
            penalty = 3.0
        score = overlap * 2.0 - penalty - idx * 0.05
        scored.append((score, idx, url))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored]


class MultiSourceCatalogScraper:
    """Searches Sociolla, Watsons Indonesia, BeautyHaul, and custom sources for HD packshots."""

    def __init__(
        self,
        config: CatalogJobConfig,
        sources: list[SourceConfig],
        on_log: LogCallback | None = None,
        on_progress: ProgressCallback | None = None,
        on_item: ItemCallback | None = None,
        cancel_event: asyncio.Event | None = None,
        resume_event: asyncio.Event | None = None,
    ) -> None:
        self.config = config
        self.sources = [s for s in sorted(sources, key=lambda x: x.priority) if s.enabled]
        if config.source_ids:
            wanted = set(config.source_ids)
            filtered = [s for s in self.sources if s.id in wanted]
            if filtered:
                self.sources = filtered
        self.on_log = on_log
        self.on_progress = on_progress
        self.on_item = on_item
        self.cancel_event = cancel_event or asyncio.Event()
        if resume_event is None:
            self.resume_event = asyncio.Event()
            self.resume_event.set()
        else:
            self.resume_event = resume_event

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

    async def _emit_item(self, item_result: dict[str, Any]) -> None:
        if self.on_item:
            res = self.on_item(item_result)
            if asyncio.iscoroutine(res):
                await res

    async def _wait_if_paused(self) -> bool:
        """Pause cleanly until resumed; returns False if cancelled while waiting."""
        while not self.resume_event.is_set():
            if self.cancel_event.is_set():
                return False
            await asyncio.sleep(0.2)
        return not self.cancel_event.is_set()

    async def run(self) -> list[dict[str, Any]]:
        """Execute batch multi-source lookup across all catalog items."""
        total = len(self.config.items)
        results: list[dict[str, Any]] = [None] * total  # type: ignore[list-item]

        if not self.sources:
            await self._log("ERROR", "Tidak ada sumber website aktif. Aktifkan minimal 1 sumber di Pengaturan.")
            return []

        source_names = ", ".join(s.name for s in self.sources)
        await self._log(
            "INFO",
            f"Memulai pencarian HD ({self.config.search_mode}) untuk {total} produk via: {source_names}",
        )

        completed_count = 0
        progress_lock = asyncio.Lock()
        sem = asyncio.Semaphore(self.config.concurrency)

        async with async_playwright() as pw, httpx.AsyncClient(
            headers={"User-Agent": DEFAULT_USER_AGENT},
            follow_redirects=True,
        ) as http_client:
            browser = await launch_chromium_resilient(pw, headless=self.config.headless)
            context = await browser.new_context(
                user_agent=USER_AGENT,
                viewport={"width": 1366, "height": 900},
                locale="id-ID",
            )
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )

            async def _worker(idx: int, item_in: CatalogItemInput) -> None:
                nonlocal completed_count
                async with sem:
                    if not await self._wait_if_paused():
                        return
                    item_res = await self._process_single_item(context, http_client, idx, total, item_in)
                    results[idx] = item_res
                    await self._emit_item(item_res)
                    async with progress_lock:
                        completed_count += 1
                        await self._progress(
                            completed_count,
                            total,
                            f"Selesai memproses {completed_count}/{total}: {item_res['search_query']}",
                        )

            try:
                await self._progress(0, total, "Menyiapkan pencarian multi-sumber...")
                await asyncio.gather(*[_worker(i, item) for i, item in enumerate(self.config.items)])
            finally:
                await context.close()
                await browser.close()

        return [r for r in results if r is not None]

    async def run_single_item(self, item_in: CatalogItemInput) -> dict[str, Any]:
        """Re-scrape a single catalog item (used by the UI 'Cari Ulang' action)."""
        async with async_playwright() as pw, httpx.AsyncClient(
            headers={"User-Agent": DEFAULT_USER_AGENT},
            follow_redirects=True,
        ) as http_client:
            browser = await launch_chromium_resilient(pw, headless=self.config.headless)
            context = await browser.new_context(
                user_agent=USER_AGENT,
                viewport={"width": 1366, "height": 900},
                locale="id-ID",
            )
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            try:
                return await self._process_single_item(context, http_client, 0, 1, item_in)
            finally:
                await context.close()
                await browser.close()

    async def _process_single_item(
        self,
        context: BrowserContext,
        http_client: httpx.AsyncClient,
        idx: int,
        total: int,
        item_in: CatalogItemInput,
    ) -> dict[str, Any]:
        cleaned = clean_product_query(
            brand=item_in.brand,
            product_name=item_in.product_name,
            variant=item_in.variant,
        )
        query = (item_in.search_query or "").strip() or cleaned.query
        item_id = item_in.item_id or f"item_{idx + 1}_{item_in.sku or 'sku'}"

        # Optionally inspect old image dimensions quickly
        old_dims: tuple[int, int] | None = None
        if item_in.old_image_url and item_in.old_image_url.startswith(("http://", "https://")):
            old_dims = await probe_remote_image_dimensions(item_in.old_image_url, client=http_client, timeout_s=4.0)

        await self._log("INFO", f"[{idx + 1}/{total}] Mencari '{query}' (SKU: {item_in.sku or '-'})")

        all_candidates: list[dict[str, Any]] = []
        source_attempts: list[dict[str, Any]] = []
        page = await context.new_page()
        page.set_default_timeout(self.config.timeout_ms)

        try:
            for src_idx, source in enumerate(self.sources):
                if not await self._wait_if_paused():
                    break

                await self._log("INFO", f"  -> [{source.name}] Mencari: {source.format_search_url(query)}")
                src_candidates, matched_title, matched_url, err_msg = await self._search_source(
                    page=page,
                    http_client=http_client,
                    source=source,
                    query=query,
                    variant_hint=item_in.variant,
                )

                hd_candidates = [c for c in src_candidates if c.get("is_hd")]
                source_attempts.append(
                    {
                        "source_id": source.id,
                        "source_name": source.name,
                        "found_count": len(src_candidates),
                        "hd_count": len(hd_candidates),
                        "matched_title": matched_title,
                        "matched_url": matched_url,
                        "error": err_msg,
                    }
                )
                all_candidates.extend(src_candidates)

                if src_candidates:
                    best_res = max((max(c.get("width", 0), c.get("height", 0)) for c in src_candidates), default=0)
                    await self._log(
                        "INFO",
                        f"  <- [{source.name}] Ditemukan {len(src_candidates)} foto ({len(hd_candidates)} HD >= {self.config.min_hd_px}px, maks {best_res}px)",
                    )
                else:
                    await self._log(
                        "WARNING",
                        f"  <- [{source.name}] Tidak ada kandidat cocok{f' ({err_msg})' if err_msg else ''}.",
                    )

                if self.config.search_mode == "priority_fallback" and hd_candidates:
                    await self._log(
                        "INFO",
                        f"  [Priority Match] Menggunakan kandidat HD dari {source.name} untuk '{query}'.",
                    )
                    break

                if src_idx < len(self.sources) - 1 and self.config.delay_seconds > 0:
                    await asyncio.sleep(self.config.delay_seconds)
        finally:
            await page.close()

        # Sort candidates globally: >=800px White BG first, then HD, then White BG, then score
        all_candidates.sort(
            key=lambda c: (
                1 if (max(c.get("width", 0), c.get("height", 0)) >= 800 and c.get("is_white_bg")) else 0,
                1 if c.get("is_hd") else 0,
                1 if c.get("is_white_bg") else 0,
                float(c.get("score", 0.0)),
            ),
            reverse=True,
        )

        # Deduplicate exact URLs across candidates while keeping highest-ranked entry
        seen_urls: set[str] = set()
        dedup_candidates: list[dict[str, Any]] = []
        for cand in all_candidates:
            u = cand["url"]
            if u not in seen_urls:
                seen_urls.add(u)
                dedup_candidates.append(cand)

        selected_cover = ""
        selected_gallery: list[str] = []
        selected_source_name = "-"
        if dedup_candidates:
            top = dedup_candidates[0]
            selected_cover = top["url"]
            selected_source_name = top["source_name"]

        if any(c.get("is_hd") for c in dedup_candidates):
            status = "found_hd"
        elif dedup_candidates:
            status = "low_res"
        else:
            status = "not_found"

        if self.config.delay_seconds > 0 and idx < total - 1:
            await asyncio.sleep(self.config.delay_seconds)

        return {
            "item_id": item_id,
            "id": item_in.id,
            "sku": item_in.sku or f"SKU-{idx + 1:03d}",
            "brand": item_in.brand or cleaned.brand,
            "raw_brand": item_in.raw_brand if item_in.raw_brand is not None else item_in.brand,
            "product_name": item_in.product_name,
            "product_status": item_in.product_status,
            "kategori": item_in.kategori,
            "deskripsi": item_in.deskripsi,
            "kandungan": item_in.kandungan,
            "cara_pakai": item_in.cara_pakai,
            "variant": item_in.variant or "Default",
            "old_image_url": item_in.old_image_url,
            "existing_photos": list(item_in.existing_photos or []),
            "old_width": old_dims[0] if old_dims else 0,
            "old_height": old_dims[1] if old_dims else 0,
            "search_query": query,
            "status": status,
            "selected_source_name": selected_source_name,
            "selected_cover_url": selected_cover,
            "selected_gallery_urls": selected_gallery,
            "candidates": dedup_candidates,
            "source_attempts": source_attempts,
        }

    async def _search_source(
        self,
        page: Page,
        http_client: httpx.AsyncClient,
        source: SourceConfig,
        query: str,
        variant_hint: str,
    ) -> tuple[list[dict[str, Any]], str, str, str]:
        """Search a single source website, navigate to best matching product, and inspect HD images."""
        search_url = source.format_search_url(query)
        try:
            await self._goto_resilient(page, search_url)
            await self._dismiss_popups(page)
            await self._auto_scroll(page, steps=3)

            # Determine if search redirected straight to a product detail page
            product_title = await self._extract_product_name(page, source)
            links_with_text = await self._extract_search_product_links(page, source)

            candidate_pages: list[str] = []
            if links_with_text:
                candidate_pages = _rank_product_links(links_with_text, query)[:2]
            elif product_title and product_title != "Produk Tanpa Nama":
                candidate_pages = [page.url]

            if not candidate_pages:
                return [], "", search_url, "Produk tidak ditemukan pada halaman hasil pencarian."

            for target_prod_url in candidate_pages:
                if target_prod_url != page.url:
                    await self._goto_resilient(page, target_prod_url)
                    await self._dismiss_popups(page)
                    await self._auto_scroll(page, steps=4)

                matched_title = await self._extract_product_name(page, source)
                if self.config.scrape_variants and variant_hint and variant_hint.lower() != "default":
                    await self._try_select_matching_variant(page, source, variant_hint)

                dom_images = await self._extract_dom_images_with_dims(page, source, page.url)
                jsonld_imgs = await self._extract_jsonld_images(page)
                og_imgs = await self._extract_og_images(page, page.url)

                # Merge while keeping DOM order first and deduplicating
                url_to_dom_dims: dict[str, tuple[int, int]] = {}
                ordered_urls: list[str] = []
                for entry in dom_images:
                    u = entry["url"]
                    ordered_urls.append(u)
                    if entry["width"] > 0 and entry["height"] > 0:
                        url_to_dom_dims[u] = (entry["width"], entry["height"])

                ordered_urls.extend(jsonld_imgs)
                ordered_urls.extend(og_imgs)
                unique_urls = deduplicate_image_urls(ordered_urls)[: self.config.max_images_per_source]
                if not unique_urls:
                    continue

                candidates = await self._build_scored_candidates(
                    urls=unique_urls,
                    dom_dims=url_to_dom_dims,
                    http_client=http_client,
                    source=source,
                    matched_title=matched_title,
                    matched_url=page.url,
                )
                if candidates:
                    return candidates, matched_title, page.url, ""

            return [], "", search_url, "Tidak ada gambar produk valid pada halaman detail."
        except Exception as exc:
            return [], "", search_url, str(exc)

    async def _build_scored_candidates(
        self,
        urls: list[str],
        dom_dims: dict[str, tuple[int, int]],
        http_client: httpx.AsyncClient,
        source: SourceConfig,
        matched_title: str,
        matched_url: str,
    ) -> list[dict[str, Any]]:
        """Probe remote image pixel dimensions in parallel and compute packshot HD scores."""

        async def _inspect(idx: int, url: str) -> dict[str, Any]:
            w, h = dom_dims.get(url, (0, 0))
            is_white_bg = False
            is_flat_icon = False
            probed = await probe_remote_image_info(url, client=http_client, timeout_s=6.0)
            if probed:
                if w <= 0 or h <= 0:
                    w = int(probed.get("width") or 0)
                    h = int(probed.get("height") or 0)
                is_white_bg = bool(probed.get("is_white_bg"))
                is_flat_icon = bool(probed.get("is_flat_icon"))

            max_dim = max(w, h)
            is_hd = max_dim >= self.config.min_hd_px if max_dim > 0 else False
            score = score_packshot_candidate(
                url,
                width=w,
                height=h,
                index_hint=idx,
                is_white_bg=is_white_bg,
            )
            return {
                "url": url,
                "source_id": source.id,
                "source_name": source.name,
                "badge_color": source.badge_color,
                "width": w,
                "height": h,
                "resolution_label": f"{w} × {h} px" if w > 0 and h > 0 else "Resolusi belum terdeteksi",
                "is_hd": is_hd,
                "is_white_bg": is_white_bg,
                "is_flat_icon": is_flat_icon,
                "score": score,
                "matched_title": matched_title,
                "product_page_url": matched_url,
            }

        inspected = await asyncio.gather(*[_inspect(i, u) for i, u in enumerate(urls)])
        # Filter out clearly tiny icons (< 120px) and flat monochrome/line-art UI icons
        cleaned = [
            c
            for c in inspected
            if not c.get("is_flat_icon")
            and not (c["width"] > 0 and c["height"] > 0 and max(c["width"], c["height"]) < 120)
        ]
        cleaned.sort(
            key=lambda c: (
                1 if (max(c.get("width", 0), c.get("height", 0)) >= 800 and c.get("is_white_bg")) else 0,
                1 if c.get("is_hd") else 0,
                1 if c.get("is_white_bg") else 0,
                float(c.get("score", 0.0)),
            ),
            reverse=True,
        )
        return cleaned

    async def _goto_resilient(self, page: Page, url: str) -> None:
        await page.goto(url, wait_until="domcontentloaded", timeout=self.config.timeout_ms)
        try:
            await page.wait_for_load_state("networkidle", timeout=min(7000, self.config.timeout_ms))
        except Exception:
            await asyncio.sleep(0.7)

    async def _dismiss_popups(self, page: Page) -> None:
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
                if await loc.is_visible(timeout=200):
                    await loc.click(timeout=400)
                    await asyncio.sleep(0.15)
            except Exception:
                continue

    async def _auto_scroll(self, page: Page, steps: int = 4) -> None:
        try:
            scroll_height = await page.evaluate("() => document.body ? document.body.scrollHeight : 0")
            if not scroll_height:
                return
            for i in range(1, steps + 1):
                y = int((scroll_height * i) / steps)
                await page.evaluate(f"window.scrollTo(0, {y})")
                await asyncio.sleep(0.2)
            await page.evaluate("window.scrollTo(0, 0)")
        except Exception:
            pass

    async def _extract_search_product_links(self, page: Page, source: SourceConfig) -> list[tuple[str, str]]:
        base_url = page.url
        base_host = urlparse(base_url).netloc
        current_norm = normalize_url(base_url)
        seen: set[str] = set()
        results: list[tuple[str, str]] = []

        for sel in parse_selectors(source.selectors.product_links):
            try:
                loc = page.locator(sel)
                cnt = await loc.count()
                for idx in range(min(cnt, 25)):
                    el = loc.nth(idx)
                    href = await el.get_attribute("href")
                    if not href or href.startswith(("#", "javascript:", "mailto:")):
                        continue
                    abs_url = normalize_url(urljoin(base_url, href))
                    if not abs_url or abs_url == current_norm or abs_url in seen:
                        continue
                    parsed = urlparse(abs_url)
                    if base_host and parsed.netloc and parsed.netloc != base_host:
                        continue
                    label = re.sub(r"\s+", " ", (await el.inner_text(timeout=500) or "")).strip()
                    seen.add(abs_url)
                    results.append((abs_url, label))
                if results:
                    return results
            except Exception:
                continue
        return results

    async def _extract_product_name(self, page: Page, source: SourceConfig) -> str:
        for sel in parse_selectors(source.selectors.product_name):
            try:
                loc = page.locator(sel).first
                if await loc.count() > 0:
                    txt = re.sub(r"\s+", " ", (await loc.inner_text(timeout=1200)).strip())
                    if txt:
                        return txt
            except Exception:
                continue
        try:
            title = (await page.title()).strip()
            if title:
                return title.split("|")[0].strip()
        except Exception:
            pass
        return "Produk Tanpa Nama"

    async def _try_select_matching_variant(self, page: Page, source: SourceConfig, variant_hint: str) -> None:
        """Click or select the variant/shade option best matching the catalog item's variant."""
        hint_tokens = _tokenize(variant_hint)
        if not hint_tokens:
            return

        for sel in parse_selectors(source.selectors.variant_options):
            try:
                loc = page.locator(sel)
                cnt = await loc.count()
                if cnt == 0:
                    continue
                first_tag = await loc.first.evaluate("el => el.tagName.toLowerCase()")
                best_idx = -1
                best_score = 0
                for idx in range(min(cnt, 40)):
                    el = loc.nth(idx)
                    label = await el.evaluate(
                        """e => {
                            const attrs = ['data-variant-name', 'data-shade', 'data-name', 'data-value', 'aria-label', 'title'];
                            for (const a of attrs) {
                                const v = e.getAttribute(a);
                                if (v && v.trim()) return v.trim();
                            }
                            const img = e.querySelector('img[alt]');
                            if (img && img.alt) return img.alt.trim();
                            return (e.innerText || e.textContent || '').trim();
                        }"""
                    )
                    overlap = len(hint_tokens & _tokenize(str(label or "")))
                    if overlap > best_score:
                        best_score = overlap
                        best_idx = idx

                if best_idx >= 0 and best_score > 0:
                    target = loc.nth(best_idx)
                    if first_tag == "option":
                        val = await target.get_attribute("value")
                        select_loc = target.locator("xpath=..")
                        if val is not None:
                            await select_loc.select_option(value=val)
                    else:
                        await target.scroll_into_view_if_needed(timeout=1200)
                        await target.click(timeout=2000)
                    await asyncio.sleep(0.45)
                    return
            except Exception:
                continue

    async def _extract_dom_images_with_dims(
        self, page: Page, source: SourceConfig, base_url: str
    ) -> list[dict[str, Any]]:
        """Extract candidate images from DOM along with natural pixel dimensions."""
        collected: list[dict[str, Any]] = []
        for sel in parse_selectors(source.selectors.image_elements):
            try:
                loc = page.locator(sel)
                if await loc.count() == 0:
                    continue
                entries = await loc.evaluate_all(
                    """els => els.map(el => {
                        const nonProductContainer = el.closest(
                            "header, nav, footer, aside, [role='navigation'], [role='banner'], " +
                            "[class*='header'], [class*='navbar'], [class*='nav-'], [class*='menu'], " +
                            "[class*='megamenu'], [class*='breadcrumb'], [class*='category'], [class*='categories'], " +
                            "[class*='usp'], [class*='benefit'], [class*='feature'], [class*='payment'], " +
                            "[class*='shipping'], [class*='footer'], [class*='sidebar'], [class*='related'], " +
                            "[class*='recommend'], [class*='similar'], [class*='cross-sell'], [class*='upsell'], " +
                            "[class*='badge']"
                        );
                        const explicitGallery = el.closest(
                            ".product-gallery, .product-media, .product-image, .product-image-gallery, " +
                            "[class*='product-gallery'], [class*='product-image'], [class*='productFullDetail']"
                        );
                        const cls = (typeof el.className === 'string' ? el.className : '').toLowerCase();
                        const hasIconClass = /(?:^|[-_\\s])(icon|logo|badge|menu)(?:$|[-_\\s])/.test(cls) && !cls.includes('product');
                        const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : {width: 0, height: 0};
                        const smallRenderedBox = rect.width > 0 && rect.height > 0 && Math.max(rect.width, rect.height) < 120;
                        if ((nonProductContainer && !explicitGallery) || hasIconClass || (!explicitGallery && smallRenderedBox)) {
                            return null;
                        }
                        const picture = el.closest('picture');
                        const sourceSrcsets = picture
                            ? Array.from(picture.querySelectorAll('source')).map(s => s.getAttribute('srcset') || s.getAttribute('data-srcset') || '').filter(Boolean)
                            : [];
                        return {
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
                            complete: !!el.complete,
                            naturalWidth: el.naturalWidth || 0,
                            naturalHeight: el.naturalHeight || 0
                        };
                    }).filter(Boolean)"""
                )
                for entry in entries:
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
                    for s_srcset in entry.get("sourceSrcsets", []):
                        attrs["data-srcset"] = s_srcset if not attrs.get("data-srcset") else f"{attrs['data-srcset']}, {s_srcset}"

                    best_url = ""
                    for cand in select_best_candidate_from_attrs(attrs, base_url=base_url):
                        if is_relevant_product_image(cand):
                            best_url = cand
                            break
                    if not best_url:
                        continue

                    # Only trust DOM naturalWidth if the chosen URL equals the rendered src
                    nw = int(entry.get("naturalWidth") or 0)
                    nh = int(entry.get("naturalHeight") or 0)
                    rendered_src = normalize_url(entry.get("src") or "", base_url=base_url)
                    if best_url != rendered_src:
                        nw, nh = 0, 0

                    collected.append({"url": best_url, "width": nw, "height": nh})

                if collected:
                    break
            except Exception:
                continue
        return collected

    async def _extract_jsonld_images(self, page: Page) -> list[str]:
        try:
            scripts = await page.locator("script[type='application/ld+json']").all_inner_texts()
            for raw in scripts:
                try:
                    data = json.loads(raw.strip())
                except Exception:
                    continue
                imgs = self._walk_jsonld_images(data)
                if imgs:
                    return imgs
        except Exception:
            pass
        return []

    def _walk_jsonld_images(self, data: Any) -> list[str]:
        if isinstance(data, list):
            for item in data:
                res = self._walk_jsonld_images(item)
                if res:
                    return res
        elif isinstance(data, dict):
            t = data.get("@type", "")
            if (isinstance(t, str) and t.lower() == "product") or (
                isinstance(t, list) and any(str(x).lower() == "product" for x in t)
            ):
                imgs_raw = data.get("image", [])
                if isinstance(imgs_raw, str):
                    return [imgs_raw]
                if isinstance(imgs_raw, list):
                    return [i["url"] if isinstance(i, dict) and "url" in i else str(i) for i in imgs_raw]
                if isinstance(imgs_raw, dict) and "url" in imgs_raw:
                    return [str(imgs_raw["url"])]
            if "@graph" in data:
                return self._walk_jsonld_images(data["@graph"])
        return []

    async def _extract_og_images(self, page: Page, base_url: str) -> list[str]:
        try:
            metas = await page.locator("meta[property='og:image'], meta[name='twitter:image']").evaluate_all(
                "els => els.map(e => e.getAttribute('content')).filter(Boolean)"
            )
            return [
                normalize_url(m, base_url=base_url)
                for m in metas
                if is_relevant_product_image(normalize_url(m, base_url=base_url))
            ]
        except Exception:
            return []
