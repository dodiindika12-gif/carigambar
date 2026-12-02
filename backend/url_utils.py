"""Utilities for extracting, normalizing, ranking, scoring, and filtering image URLs."""

from __future__ import annotations

import re
from typing import Iterable
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

IGNORED_KEYWORDS = (
    "favicon",
    "sprite",
    "spacer",
    "blank.gif",
    "loading.gif",
    "spinner",
    "placeholder",
    "pixel.gif",
    "1x1",
    "logo",
    "brand-logo",
    "payment",
    "mastercard",
    "visa",
    "gopay",
    "ovo",
    "dana",
    "qris",
    "badge-halal",
    "bpom",
    "app-store",
    "google-play",
    "social-",
    "facebook",
    "instagram",
    "tiktok",
    "youtube",
    "whatsapp",
    "twitter",
    "icon-",
    "/icon/",
    "/icons/",
    "_icon",
    "-icon.",
    "ic_",
    "category-icon",
    "cat-icon",
    "/category/",
    "/categories/",
    "/menu/",
    "megamenu",
    "/usp/",
    "/benefit/",
    "/features/",
    "free-shipping",
    "guarantee",
    "authentic",
    "no-image",
    "default-product",
    "chevron",
    "arrow",
    "star-rating",
    "banner-promo",
)

RESIZE_PARAM_KEYS = {"w", "width", "h", "height", "size", "imwidth", "resize"}


def parse_srcset(srcset_value: str, base_url: str = "") -> list[tuple[str, float]]:
    """Parse a standard HTML srcset string into (absolute_url, score) pairs."""
    if not srcset_value:
        return []

    candidates: list[tuple[str, float]] = []
    parts = re.split(r",\s*(?=[^\s,]+(?:\s+\d+(?:\.\d+)?[wx])?(?:\s*,|\s*$))", srcset_value.strip())
    for part in parts:
        tokens = part.strip().split()
        if not tokens:
            continue
        raw_url = tokens[0].strip()
        if not raw_url or raw_url.startswith("data:"):
            continue
        abs_url = urljoin(base_url, raw_url) if base_url else raw_url
        score = 1.0
        if len(tokens) > 1:
            desc = tokens[1].lower().strip()
            if desc.endswith("w"):
                try:
                    score = float(desc[:-1])
                except ValueError:
                    score = 1.0
            elif desc.endswith("x"):
                try:
                    score = float(desc[:-1]) * 1000.0
                except ValueError:
                    score = 1000.0
        candidates.append((abs_url, score))

    candidates.sort(key=lambda item: item[1], reverse=True)
    return candidates


def pick_best_from_srcset(srcset_value: str, base_url: str = "") -> str | None:
    """Return the highest-resolution URL from an HTML srcset attribute."""
    parsed = parse_srcset(srcset_value, base_url=base_url)
    return parsed[0][0] if parsed else None


def is_relevant_product_image(
    url: str,
    width: int | float | None = None,
    height: int | float | None = None,
    min_dimension: int = 80,
) -> bool:
    """Filter out icons, logos, SVGs, data URIs, and tiny tracking images."""
    if not url:
        return False
    lowered = url.strip().lower()
    if lowered.startswith(("data:", "blob:", "javascript:", "about:")):
        return False
    if not lowered.startswith(("http://", "https://", "file://")):
        return False

    parsed = urlparse(lowered)
    path = parsed.path

    if path.endswith((".svg", ".ico")):
        return False

    for kw in IGNORED_KEYWORDS:
        if kw in lowered:
            return False

    if width is not None and height is not None and width > 0 and height > 0:
        if width < min_dimension and height < min_dimension:
            return False

    return True


def normalize_url(raw_url: str, base_url: str = "") -> str:
    """Resolve relative URLs and strip fragment identifiers."""
    if not raw_url:
        return ""
    resolved = urljoin(base_url, raw_url.strip()) if base_url else raw_url.strip()
    parsed = urlparse(resolved)
    if parsed.scheme in ("http", "https") and not parsed.netloc:
        return ""
    clean = parsed._replace(fragment="")
    return urlunparse(clean)


def _canonical_dedup_key(url: str) -> tuple[str, int]:
    """Build a canonical key to merge resized CDN duplicates and prefer higher resolution."""
    parsed = urlparse(url)
    qs = parse_qs(parsed.query, keep_blank_values=False)

    resolution_hint = 0
    filtered_qs: dict[str, list[str]] = {}
    for key, values in qs.items():
        lk = key.lower()
        if lk in RESIZE_PARAM_KEYS:
            for val in values:
                digits = re.findall(r"\d+", val)
                if digits:
                    resolution_hint = max(resolution_hint, int(digits[0]))
            continue
        if lk in {"quality", "q", "auto", "format", "fm"}:
            continue
        filtered_qs[key] = values

    clean_path = re.sub(r"_(?:\d{2,4}x\d{2,4}|small|thumb|medium)(?=\.[a-z0-9]+$)", "", parsed.path, flags=re.I)
    if clean_path != parsed.path:
        dim_match = re.search(r"_(\d{2,4})x(\d{2,4})", parsed.path)
        if dim_match:
            resolution_hint = max(resolution_hint, int(dim_match.group(1)))
    else:
        resolution_hint = max(resolution_hint, 10000) if not qs else resolution_hint

    canonical_query = urlencode(sorted(filtered_qs.items()), doseq=True)
    key_url = urlunparse(parsed._replace(path=clean_path, query=canonical_query, fragment=""))
    return key_url, resolution_hint


def deduplicate_image_urls(urls: Iterable[str]) -> list[str]:
    """Deduplicate image URLs while preserving order and favoring higher resolution."""
    best_by_key: dict[str, tuple[int, int, str]] = {}
    order_counter = 0

    for raw in urls:
        cleaned = normalize_url(raw)
        if not is_relevant_product_image(cleaned):
            continue
        key, score = _canonical_dedup_key(cleaned)
        if key not in best_by_key:
            best_by_key[key] = (order_counter, score, cleaned)
            order_counter += 1
        else:
            existing_order, existing_score, _ = best_by_key[key]
            if score > existing_score:
                best_by_key[key] = (existing_order, score, cleaned)

    ordered = sorted(best_by_key.values(), key=lambda item: item[0])
    return [item[2] for item in ordered]


def select_best_candidate_from_attrs(
    attrs: dict[str, str | None],
    base_url: str = "",
) -> list[str]:
    """Extract candidate image URLs from element attributes ranked from highest to lowest quality."""
    candidates: list[str] = []

    high_res_keys = (
        "data-zoom-image",
        "data-large_image",
        "data-full-src",
        "data-high-res-src",
        "data-original",
        "data-lazy-src",
        "data-src",
    )
    for key in high_res_keys:
        val = attrs.get(key)
        if val:
            norm = normalize_url(val, base_url=base_url)
            if norm:
                candidates.append(norm)

    for srcset_key in ("data-srcset", "srcset"):
        srcset_val = attrs.get(srcset_key)
        if srcset_val:
            best = pick_best_from_srcset(srcset_val, base_url=base_url)
            if best:
                candidates.append(best)

    src_val = attrs.get("src")
    if src_val:
        norm = normalize_url(src_val, base_url=base_url)
        if norm:
            candidates.append(norm)

    return candidates


def score_packshot_candidate(
    url: str,
    width: int = 0,
    height: int = 0,
    index_hint: int = 0,
    is_white_bg: bool = False,
) -> float:
    """
    Score candidate image for HD clean packshot suitability (higher is better).

    Favors:
      - High pixel dimensions (>= 800px) with detected pure white background
      - Square or near-square packshot aspect ratio (0.75..1.35)
      - Primary gallery position (low index_hint)
      - Non-lifestyle/non-banner URL hints
    """
    score = 0.0
    max_dim = max(width, height)
    min_dim = min(width, height) if width > 0 and height > 0 else max_dim

    if min_dim >= 1000:
        score += 120.0
    elif min_dim >= 800:
        score += 105.0
    elif min_dim >= 700:
        score += 90.0
    elif min_dim >= 500:
        score += 70.0
    elif min_dim >= 300:
        score += 30.0
    elif min_dim > 0:
        score += 5.0
    else:
        score += 40.0

    if is_white_bg:
        score += 80.0 if max_dim >= 800 else 35.0

    if width > 0 and height > 0:
        ratio = width / height
        if 0.85 <= ratio <= 1.18:
            score += 30.0
        elif 0.65 <= ratio <= 1.45:
            score += 15.0
        else:
            score -= 20.0

    low = url.lower()
    if any(k in low for k in ("packshot", "front", "main", "primary", "zoom", "large", "original", "1080", "1200")):
        score += 12.0
    if any(k in low for k in ("swatch", "texture", "lifestyle", "model", "banner", "promo", "thumb")):
        score -= 15.0

    score -= min(index_hint, 10) * 2.5
    return round(score, 2)
