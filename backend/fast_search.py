"""Pure-HTTP multi-source packshot search & SSRF-safe image proxy for Vercel serverless."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import socket
import time
from typing import Any
from urllib.parse import quote_plus, urlparse

import httpx

from backend.config import CatalogItemInput
from backend.image_tools import DEFAULT_USER_AGENT, probe_remote_image_info
from backend.query_cleaner import clean_product_query
from backend.url_utils import (
    deduplicate_image_urls,
    is_relevant_product_image,
    normalize_url,
    score_packshot_candidate,
)

# Official brand storefronts running Shopify /products.json (instant studio packshots)
KNOWN_SHOPIFY_STORES: dict[str, str] = {
    "glad2glow": "https://www.glad2glow.com",
    "g2g": "https://www.glad2glow.com",
    "cosrx": "https://www.cosrx.com",
    "skintific": "https://www.skintific.com",
    "theoriginote": "https://www.theoriginote.com",
    "originote": "https://www.theoriginote.com",
}

BAD_IMAGE_HOST_KEYWORDS = (
    "shopee",
    "tokopedia",
    "lazada",
    "bukalapak",
    "blibli",
    "tiktokcdn",
    "fbcdn",
    "pinterest",
)

SHOPIFY_CACHE_TTL_SECONDS = 900
_shopify_catalog_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

GUARDIAN_GRAPHQL_QUERY = """
query SearchProducts($search: String!, $pageSize: Int!) {
  products(search: $search, pageSize: $pageSize) {
    items {
      name
      sku
      url_key
      image { url }
      small_image { url }
      media_gallery { url label disabled }
      ... on ConfigurableProduct {
        variants {
          product {
            name
            sku
            image { url }
            media_gallery { url label disabled }
          }
        }
      }
    }
  }
}
"""


def validate_public_http_url(url: str) -> str:
    """Validate HTTP(S) URL and reject private/loopback destinations to mitigate SSRF."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL tidak valid: wajib diawali http:// atau https://.")
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        raise ValueError("Host lokal/privat tidak diizinkan.")
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
            raise ValueError("Alamat IP privat tidak diizinkan.")
    except ValueError as exc:
        if "tidak diizinkan" in str(exc):
            raise
        try:
            infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
            for info in infos:
                resolved_ip = ipaddress.ip_address(info[4][0])
                if (
                    resolved_ip.is_private
                    or resolved_ip.is_loopback
                    or resolved_ip.is_link_local
                    or resolved_ip.is_reserved
                ):
                    raise ValueError("Resolusi DNS mengarah ke jaringan privat.")
        except socket.gaierror:
            pass
    return cleaned


PRODUCT_FORM_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("deodorant", ("roll on", "roll-on", "deodorant", "antiperspirant")),
    ("face_mist", ("face mist", "setting spray")),
    ("body_mist", ("body mist", "fragrance mist", "eau de parfum", "eau de toilette", "parfum", "perfume", "cologne")),
    ("cushion", ("cushion",)),
    ("sunscreen", ("sunscreen", "sunblock", "sun gel", "sun cream", "sun fluid")),
    ("cleanser", ("facial wash", "face wash", "cleanser", "cleansing gel", "cleansing foam", "sabun cuci muka")),
    ("micellar", ("micellar",)),
    ("toner", ("toner", "skin refiner")),
    ("lip", ("lip cream", "lip tint", "lipstick", "lip matte", "lip gloss", "lip balm", "lip serum")),
    ("acne_patch", ("acne patch", "pimple patch")),
    ("eye_lash", ("eyelash", "lash serum", "brow serum", "eye serum", "eye cream")),
    ("shampoo", ("shampoo", "sampo", "conditioner", "hair serum", "hair mask", "hair tonic")),
    ("scrub", ("body scrub", "lulur")),
    ("powder", ("loose powder", "compact powder", "two way cake", "bedak")),
)

NON_DISTINCTIVE_TOKENS = {
    "ml", "gr", "mg", "oz", "for", "her", "him", "with", "and", "the", "of", "in",
    "pcs", "pc", "full", "refill", "size", "new", "edition", "original", "bpom",
}


def _detect_product_forms(text: str) -> set[str]:
    low = f" {(text or '').lower()} "
    matched: set[str] = set()
    for group_name, phrases in PRODUCT_FORM_GROUPS:
        for ph in phrases:
            if re.search(rf"\b{re.escape(ph)}\b", low):
                matched.add(group_name)
                break
    return matched


def is_confident_product_match(
    brand: str,
    product_name: str,
    candidate_title: str,
    kategori: str = "",
) -> tuple[bool, float]:
    """
    Verify candidate product belongs to the same product type and shares distinctive core tokens.
    Prevents false positives where only brand + volume match (e.g. Wardah Roll On 60ml vs Wardah Face Mist 60ml).
    """
    if not candidate_title.strip():
        return False, 0.0

    expected_text = f"{product_name} {kategori}".strip()
    expected_forms = _detect_product_forms(expected_text)
    candidate_forms = _detect_product_forms(candidate_title)
    if expected_forms and candidate_forms and not (expected_forms & candidate_forms):
        return False, 0.0

    brand_tokens = set(_tokenize_norm(brand))
    if "g2g" in brand_tokens or "glad2glow" in brand_tokens:
        brand_tokens |= {"g2g", "glad2glow"}

    exp_core = {
        t
        for t in _tokenize_norm(product_name)
        if t not in brand_tokens and t not in NON_DISTINCTIVE_TOKENS and not t.isdigit()
    }
    cand_core = {
        t
        for t in _tokenize_norm(candidate_title)
        if t not in brand_tokens and t not in NON_DISTINCTIVE_TOKENS and not t.isdigit()
    }
    if not exp_core or not cand_core:
        return False, 0.0

    shared = exp_core & cand_core
    if not shared:
        return False, 0.0

    core_ratio = len(shared) / max(len(exp_core), 1)
    if len(exp_core) >= 2 and core_ratio < 0.45 and len(shared) < 2:
        return False, 0.0

    full_sim = _text_similarity_score(product_name, candidate_title)
    return True, full_sim


def _tokenize_norm(text: str) -> list[str]:
    cleaned = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()
    return [t for t in cleaned.split() if len(t) >= 2 or t.isdigit()]


def _extract_variant_signals(text: str) -> set[str]:
    low = (text or "").lower()
    signals: set[str] = set()
    for match in re.findall(r"\b\d{1,4}\s?(?:ml|gr|g|mg|oz)\b", low):
        signals.add(re.sub(r"\s+", "", match))
    for code in re.findall(r"\b0[0-9]\b", low):
        signals.add(code)
    for word in ("refill", "full", "mini", "travel", "matte", "glow", "serum", "gel", "cream", "cushion"):
        if re.search(rf"\b{word}\b", low):
            signals.add(word)
    return signals


def _text_similarity_score(query_text: str, candidate_text: str) -> float:
    q_tokens = set(_tokenize_norm(query_text))
    c_tokens = set(_tokenize_norm(candidate_text))
    if not q_tokens or not c_tokens:
        return 0.0
    overlap = len(q_tokens & c_tokens) / max(len(q_tokens), 1)
    q_sig = _extract_variant_signals(query_text)
    c_sig = _extract_variant_signals(candidate_text)
    sig_bonus = 0.25 * len(q_sig & c_sig)
    # Penalize refill/full mismatch when query explicitly specifies refill or full
    penalty = 0.0
    if "refill" in q_sig and "refill" not in c_sig:
        penalty -= 0.45
    elif "refill" not in q_sig and "refill" in c_sig:
        penalty -= 0.35
    return overlap + sig_bonus + penalty


def _resolve_shopify_store_url(brand: str, query: str, override_domain: str = "") -> str:
    if override_domain.strip():
        dom = override_domain.strip()
        if not dom.startswith(("http://", "https://")):
            dom = f"https://{dom}"
        return dom.rstrip("/")
    combined = f"{brand} {query}".lower()
    for key, store_url in KNOWN_SHOPIFY_STORES.items():
        if re.search(rf"\b{re.escape(key)}\b", combined):
            return store_url
    return ""


async def _fetch_shopify_catalog(client: httpx.AsyncClient, store_url: str) -> list[dict[str, Any]]:
    now = time.monotonic()
    cached = _shopify_catalog_cache.get(store_url)
    if cached and (now - cached[0]) < SHOPIFY_CACHE_TTL_SECONDS:
        return cached[1]

    all_products: list[dict[str, Any]] = []
    for page in range(1, 5):
        url = f"{store_url}/products.json?limit=250&page={page}"
        try:
            resp = await client.get(url, headers={"User-Agent": DEFAULT_USER_AGENT}, timeout=12.0)
            if resp.status_code != 200:
                break
            data = resp.json()
            batch = data.get("products") or []
            if not batch:
                break
            all_products.extend(batch)
            if len(batch) < 250:
                break
        except Exception:
            break

    if all_products:
        _shopify_catalog_cache[store_url] = (now, all_products)
    return all_products


async def _search_shopify_store(
    client: httpx.AsyncClient,
    store_url: str,
    query: str,
    raw_name: str,
    brand: str = "",
) -> list[dict[str, Any]]:
    products = await _fetch_shopify_catalog(client, store_url)
    if not products:
        return []

    search_ref = f"{raw_name} {query}".strip()
    ranked: list[tuple[float, dict[str, Any], list[str]]] = []
    for prod in products:
        p_title = str(prod.get("title") or "")
        ok, _ = is_confident_product_match(brand, raw_name or query, p_title)
        if not ok:
            continue
        p_images = [str(im.get("src") or "") for im in (prod.get("images") or []) if im.get("src")]
        variants = prod.get("variants") or []
        best_score = _text_similarity_score(search_ref, p_title)
        cand_urls = list(p_images[:4])

        for var in variants:
            v_title = str(var.get("title") or "")
            if v_title and v_title.lower() != "default title":
                v_score = _text_similarity_score(search_ref, f"{p_title} {v_title}")
                if v_score > best_score:
                    best_score = v_score
                    feat = var.get("featured_image") or {}
                    if isinstance(feat, dict) and feat.get("src"):
                        cand_urls = [str(feat["src"])] + [u for u in cand_urls if u != feat["src"]]

        if best_score >= 0.42 and cand_urls:
            ranked.append((best_score, prod, cand_urls))

    ranked.sort(key=lambda item: item[0], reverse=True)
    host_label = urlparse(store_url).netloc.replace("www.", "")
    out: list[dict[str, Any]] = []
    for _, prod, urls in ranked[:2]:
        for u in urls[:3]:
            out.append(
                {
                    "source_id": "shopify_official",
                    "source_name": f"Official ({host_label})",
                    "badge_color": "#0F766E",
                    "url": normalize_url(u),
                }
            )
    return out


async def _search_guardian_graphql(
    client: httpx.AsyncClient,
    query: str,
    raw_name: str,
    brand: str = "",
) -> list[dict[str, Any]]:
    search_terms = [query]
    tokens = _tokenize_norm(query)
    if len(tokens) > 4:
        search_terms.append(" ".join(tokens[:4]))

    items_found: list[dict[str, Any]] = []
    for term in search_terms:
        try:
            resp = await client.post(
                "https://guardianindonesia.co.id/graphql",
                json={"query": GUARDIAN_GRAPHQL_QUERY, "variables": {"search": term, "pageSize": 10}},
                headers={"User-Agent": DEFAULT_USER_AGENT, "Content-Type": "application/json"},
                timeout=12.0,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            items = (((data or {}).get("data") or {}).get("products") or {}).get("items") or []
            if items:
                items_found = items
                break
        except Exception:
            continue

    if not items_found:
        return []

    search_ref = f"{raw_name} {query}".strip()
    scored: list[tuple[float, list[str]]] = []
    for prod in items_found:
        p_name = str(prod.get("name") or "")
        ok, sim = is_confident_product_match(brand, raw_name or query, p_name)
        if not ok:
            continue
        urls: list[str] = []
        img = (prod.get("image") or {}).get("url")
        if img:
            urls.append(str(img))
        for m in prod.get("media_gallery") or []:
            if m and not m.get("disabled") and m.get("url"):
                urls.append(str(m["url"]))
        for var in prod.get("variants") or []:
            vp = (var or {}).get("product") or {}
            v_sim = _text_similarity_score(search_ref, str(vp.get("name") or p_name))
            if v_sim > sim:
                sim = v_sim
                v_img = (vp.get("image") or {}).get("url")
                if v_img:
                    urls.insert(0, str(v_img))
        if sim >= 0.35 and urls:
            scored.append((sim, urls))

    scored.sort(key=lambda x: x[0], reverse=True)
    out: list[dict[str, Any]] = []
    for _, urls in scored[:2]:
        for u in urls[:3]:
            out.append(
                {
                    "source_id": "guardian",
                    "source_name": "Guardian Indonesia",
                    "badge_color": "#C2410C",
                    "url": normalize_url(u),
                }
            )
    return out


async def _search_incidecoder(client: httpx.AsyncClient, query: str) -> list[dict[str, Any]]:
    try:
        search_url = f"https://incidecoder.com/search?query={quote_plus(query)}"
        resp = await client.get(search_url, headers={"User-Agent": DEFAULT_USER_AGENT}, timeout=10.0)
        if resp.status_code != 200:
            return []
        links = re.findall(r'href="(/products/[^"]+)"', resp.text)
        if not links:
            return []
        prod_resp = await client.get(
            f"https://incidecoder.com{links[0]}",
            headers={"User-Agent": DEFAULT_USER_AGENT},
            timeout=10.0,
        )
        if prod_resp.status_code != 200:
            return []
        imgs = re.findall(r'https://incidecoder-content\.storage\.googleapis\.com/[^"\'\s>]+', prod_resp.text)
        # Prefer @2x or highest resolution product packshot
        imgs_sorted = sorted(deduplicate_image_urls(imgs), key=lambda u: ("@2x" in u, "products/" in u), reverse=True)
        return [
            {
                "source_id": "incidecoder",
                "source_name": "INCI Decoder",
                "badge_color": "#475569",
                "url": u,
            }
            for u in imgs_sorted[:2]
        ]
    except Exception:
        return []


async def _search_beautyhaul_http(client: httpx.AsyncClient, query: str) -> list[dict[str, Any]]:
    try:
        resp = await client.get(
            f"https://www.beautyhaul.com/search?q={quote_plus(query)}",
            headers={"User-Agent": DEFAULT_USER_AGENT},
            timeout=10.0,
        )
        if resp.status_code != 200:
            return []
        imgs = re.findall(r'https://[^\s"\'<>]+beautyhaul[^\s"\'<>]+\.(?:jpg|jpeg|png|webp)', resp.text, flags=re.I)
        out: list[dict[str, Any]] = []
        for u in deduplicate_image_urls(imgs)[:3]:
            out.append(
                {
                    "source_id": "beautyhaul",
                    "source_name": "BeautyHaul",
                    "badge_color": "#1D4ED8",
                    "url": u,
                }
            )
        return out
    except Exception:
        return []


async def _search_web_images_api(client: httpx.AsyncClient, query: str) -> list[dict[str, Any]]:
    """Optional Google Images fallback via SERPER_API_KEY or GOOGLE_CSE_API_KEY + GOOGLE_CSE_CX."""
    serper_key = (os.environ.get("SERPER_API_KEY") or "").strip()
    if serper_key:
        try:
            resp = await client.post(
                "https://google.serper.dev/images",
                headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
                json={"q": f"{query} product packshot", "num": 8},
                timeout=12.0,
            )
            if resp.status_code == 200:
                images = (resp.json() or {}).get("images") or []
                results: list[dict[str, Any]] = []
                for im in images:
                    img_url = str(im.get("imageUrl") or "").strip()
                    low = img_url.lower()
                    if not img_url or any(bad in low for bad in BAD_IMAGE_HOST_KEYWORDS):
                        continue
                    results.append(
                        {
                            "source_id": "google_images",
                            "source_name": "Google Images",
                            "badge_color": "#6D28D9",
                            "url": normalize_url(img_url),
                        }
                    )
                if results:
                    return results[:5]
        except Exception:
            pass

    cse_key = (os.environ.get("GOOGLE_CSE_API_KEY") or "").strip()
    cse_cx = (os.environ.get("GOOGLE_CSE_CX") or "").strip()
    if cse_key and cse_cx:
        try:
            resp = await client.get(
                "https://www.googleapis.com/customsearch/v1",
                params={
                    "key": cse_key,
                    "cx": cse_cx,
                    "q": f"{query} product",
                    "searchType": "image",
                    "num": 6,
                },
                timeout=12.0,
            )
            if resp.status_code == 200:
                items = (resp.json() or {}).get("items") or []
                results = []
                for it in items:
                    link = str(it.get("link") or "").strip()
                    low = link.lower()
                    if not link or any(bad in low for bad in BAD_IMAGE_HOST_KEYWORDS):
                        continue
                    results.append(
                        {
                            "source_id": "google_images",
                            "source_name": "Google Images",
                            "badge_color": "#6D28D9",
                            "url": normalize_url(link),
                        }
                    )
                return results[:5]
        except Exception:
            pass

    return []


async def _probe_and_score_candidates(
    client: httpx.AsyncClient,
    raw_candidates: list[dict[str, Any]],
    min_hd_px: int,
) -> list[dict[str, Any]]:
    seen_urls: set[str] = set()
    deduped_raw: list[dict[str, Any]] = []
    for c in raw_candidates:
        url = c.get("url") or ""
        if url and url not in seen_urls and is_relevant_product_image(url):
            seen_urls.add(url)
            deduped_raw.append(c)

    deduped_raw = deduped_raw[:10]
    sem = asyncio.Semaphore(5)

    async def _probe(idx: int, cand: dict[str, Any]) -> dict[str, Any] | None:
        async with sem:
            info = await probe_remote_image_info(cand["url"], client=client)
        if info and info.get("is_flat_icon"):
            return None
        w = info["width"] if info else 0
        h = info["height"] if info else 0
        is_white = bool(info["is_white_bg"]) if info else False
        max_dim = max(w, h)
        if w > 0 and h > 0 and max_dim < 180:
            return None
        score = score_packshot_candidate(
            url=cand["url"],
            width=w,
            height=h,
            index_hint=idx,
            is_white_bg=is_white,
        )
        if cand["source_id"] == "shopify_official":
            score += 35.0
        return {
            "url": cand["url"],
            "source_id": cand["source_id"],
            "source_name": cand["source_name"],
            "badge_color": cand["badge_color"],
            "width": w,
            "height": h,
            "is_hd": max_dim >= min_hd_px if max_dim > 0 else False,
            "is_white_bg": is_white,
            "resolution_label": f"{w}×{h}px" if w and h else "Dimensi N/A",
            "score": round(score, 2),
        }

    probed = await asyncio.gather(*(_probe(i, c) for i, c in enumerate(deduped_raw)))
    candidates = [p for p in probed if p is not None]
    candidates.sort(key=lambda c: (c["is_hd"], c["score"]), reverse=True)
    return candidates


async def search_single_sku_fast(
    item_in: CatalogItemInput,
    source_ids: list[str] | None = None,
    min_hd_px: int = 500,
    shopify_domain: str = "",
    search_mode: str = "priority_fallback",
) -> dict[str, Any]:
    """Run a fast Playwright-free HTTP packshot lookup prioritizing Shopify #1 (<5s)."""
    cleaned = clean_product_query(
        brand=item_in.brand,
        product_name=item_in.product_name,
        variant="" if item_in.variant == "Default" else item_in.variant,
    )
    query = (item_in.search_query or "").strip() or cleaned.query
    enabled_set = {s.strip().lower() for s in (source_ids or []) if s.strip()}

    candidates: list[dict[str, Any]] = []
    raw_candidates: list[dict[str, Any]] = []
    async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
        # Priority #1: Shopify Official Brand Store
        shopify_enabled = not enabled_set or "shopify" in enabled_set or "shopify_official" in enabled_set
        store_url = _resolve_shopify_store_url(item_in.brand, query, override_domain=shopify_domain)
        if shopify_enabled and store_url:
            shopify_hits = await _search_shopify_store(client, store_url, query, item_in.product_name, brand=item_in.brand)
            if shopify_hits:
                raw_candidates.extend(shopify_hits)
                if search_mode == "priority_fallback":
                    shopify_probed = await _probe_and_score_candidates(client, shopify_hits, min_hd_px)
                    if any(c["is_hd"] for c in shopify_probed):
                        candidates = shopify_probed

        if not candidates:
            tasks = []
            if not enabled_set or "guardian" in enabled_set:
                tasks.append(_search_guardian_graphql(client, query, item_in.product_name, brand=item_in.brand))
            if not enabled_set or "beautyhaul" in enabled_set:
                tasks.append(_search_beautyhaul_http(client, query))

            if tasks:
                batches = await asyncio.gather(*tasks, return_exceptions=True)
                for batch in batches:
                    if isinstance(batch, list):
                        raw_candidates.extend(batch)

            if len(raw_candidates) < 2:
                inci_hits = await _search_incidecoder(client, query)
                raw_candidates.extend(inci_hits)
            if len(raw_candidates) < 2:
                web_hits = await _search_web_images_api(client, query)
                raw_candidates.extend(web_hits)

            candidates = await _probe_and_score_candidates(client, raw_candidates, min_hd_px)

    selected_cover = candidates[0]["url"] if candidates else ""
    selected_source = candidates[0]["source_name"] if candidates else "-"
    if not candidates:
        status = "not_found"
    elif any(c["is_hd"] for c in candidates):
        status = "found_hd"
    else:
        status = "low_res"

    return {
        "item_id": item_in.item_id or f"item_{item_in.sku[:16]}",
        "id": item_in.id,
        "sku": item_in.sku,
        "brand": item_in.brand or cleaned.brand,
        "raw_brand": item_in.raw_brand if item_in.raw_brand is not None else item_in.brand,
        "product_name": item_in.product_name,
        "product_status": item_in.product_status,
        "kategori": item_in.kategori,
        "deskripsi": item_in.deskripsi,
        "kandungan": item_in.kandungan,
        "cara_pakai": item_in.cara_pakai,
        "variant": item_in.variant or cleaned.variant_part or "Default",
        "old_image_url": item_in.old_image_url,
        "existing_photos": list(item_in.existing_photos),
        "search_query": query,
        "auto_query": cleaned.query,
        "status": status,
        "candidates": candidates,
        "selected_cover_url": selected_cover,
        "selected_gallery_urls": [],
        "selected_source_name": selected_source,
        "matched_sources": sorted({c["source_name"] for c in candidates}),
        "error": "",
    }
