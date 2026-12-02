"""Configuration models, e-commerce preset profiles, and multi-source settings store."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from pydantic import BaseModel, Field, field_validator

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SOURCES_CONFIG_PATH = DATA_DIR / "sources_config.json"
TMP_SOURCES_CONFIG_PATH = Path("/tmp/beauty_catalog_sources.json")


def is_vercel_runtime() -> bool:
    """Return True when running inside a Vercel serverless environment."""
    return bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))


def is_playwright_available() -> bool:
    """Return True when Playwright is installed in the current Python environment."""
    return importlib.util.find_spec("playwright") is not None


class SelectorConfig(BaseModel):
    """CSS or XPath selectors used during scraping."""

    product_name: str = Field(
        default="h1.product-name, .product-title, [data-testid='product-name'], h1",
        description="Selector CSS/XPath untuk nama produk",
    )
    product_links: str = Field(
        default="a.product-card-link, .product-card a[href], .product-item a[href], a[href*='/product']",
        description="Selector CSS/XPath untuk link produk di halaman kategori/pencarian",
    )
    variant_container: str = Field(
        default=".variant-list, .shade-list, [class*='variant'], [class*='swatch']",
        description="Selector CSS/XPath kontainer varian",
    )
    variant_options: str = Field(
        default=(
            ".variant-item, .shade-item, [class*='swatch'] button, "
            "[class*='variant'] button, select[name*='variant'] option, select[name*='shade'] option"
        ),
        description="Selector CSS/XPath tiap opsi varian/shade/ukuran",
    )
    image_elements: str = Field(
        default=(
            ".product-gallery img, .product-images img, [class*='gallery'] img, "
            "[class*='slider'] img, .swiper-slide img, main img"
        ),
        description="Selector CSS/XPath elemen gambar produk",
    )
    next_page: str = Field(
        default="a[rel='next'], .pagination .next a, button[aria-label*='Next']",
        description="Selector CSS/XPath tombol halaman berikutnya",
    )


class SourceConfig(BaseModel):
    """Configurable target source website for Beauty Catalog HD Cover Updater."""

    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    base_url: str
    search_url_template: str = Field(
        description="Template URL pencarian berisi placeholder {query}, mis. https://www.sociolla.com/search?q={query}"
    )
    enabled: bool = True
    priority: int = Field(default=1, ge=1, le=99)
    badge_color: str = Field(default="#9D2B48")
    notes: str = ""
    selectors: SelectorConfig = Field(default_factory=SelectorConfig)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith(("http://", "https://", "file://")):
            cleaned = f"https://{cleaned}"
        return cleaned

    def format_search_url(self, query: str) -> str:
        """Render the search URL with URL-encoded product query."""
        encoded = quote_plus((query or "").strip())
        if "{query}" in self.search_url_template:
            return self.search_url_template.replace("{query}", encoded)
        sep = "&" if "?" in self.search_url_template else "?"
        return f"{self.search_url_template}{sep}q={encoded}"


def default_sources() -> list[SourceConfig]:
    """Built-in priority sources starting with Shopify Brand Store (#1), Guardian, BeautyHaul, Sociolla, Watsons."""
    return [
        SourceConfig(
            id="shopify",
            name="Shopify Brand Store",
            base_url="https://www.glad2glow.com/",
            search_url_template="https://www.glad2glow.com/search?q={query}",
            enabled=True,
            priority=1,
            badge_color="#047857",
            notes="Sumber utama #1 packshot studio resmi brand berbasis Shopify (otomatis untuk Glad2Glow, COSRX, Skintific, Originote, atau domain Shopify kustom).",
            selectors=SelectorConfig(
                product_name=".product__title h1, h1.product-single__title, .product__title, h1",
                product_links="a.full-unstyled-link[href*='/products/'], a[href*='/products/']",
                variant_container="variant-radios, variant-selects, .product-form__input, .swatch",
                variant_options=(
                    "variant-radios label, .product-form__input input[type='radio'] + label, "
                    ".swatch-element, variant-selects select option, select[name*='options'] option"
                ),
                image_elements=(
                    ".product__media img, .product__media-list img, "
                    ".product-single__photo img, .media-gallery img, main img"
                ),
                next_page="a.pagination__item--prev + a, a[rel='next'], .pagination a[aria-label*='Next']",
            ),
        ),
        SourceConfig(
            id="guardian",
            name="Guardian Indonesia",
            base_url="https://guardianindonesia.co.id/",
            search_url_template="https://guardianindonesia.co.id/search.html?query={query}",
            enabled=True,
            priority=2,
            badge_color="#C2410C",
            notes="Sumber kedua via GraphQL cepat untuk produk skincare, kosmetik, dan personal care dari Guardian Indonesia.",
            selectors=SelectorConfig(
                product_name="h1[class*='productFullDetail-productName'], [class*='productFullDetail'] h1, h1.product-name, h1",
                product_links="a[class*='item-name'], [class*='gallery-items'] a[href$='.html'], [class*='item-root'] a[href$='.html']",
                variant_container="[class*='options-root'], [class*='tileList'], .variant-list, [class*='swatch']",
                variant_options="[class*='tile-root'], [class*='swatch-root'], button[class*='tile'], [class*='variant'] button, select option",
                image_elements=(
                    "[class*='carousel-currentImage'], [class*='thumbnail-image'], "
                    "[class*='productFullDetail'] img[src*='/media/catalog/product/'], "
                    "img[src*='/media/catalog/product/']"
                ),
                next_page="button[aria-label*='Next'], [class*='pagination'] button[name*='next'], a[rel='next']",
            ),
        ),
        SourceConfig(
            id="beautyhaul",
            name="BeautyHaul",
            base_url="https://www.beautyhaul.com/",
            search_url_template="https://www.beautyhaul.com/search?q={query}",
            enabled=True,
            priority=3,
            badge_color="#1D4ED8",
            notes="Sumber ketiga dengan katalog brand lokal Indonesia & packshot studio resolusi tinggi.",
            selectors=SelectorConfig(
                product_name="h1.product-title, h1.product-name, .product-info h1, h1",
                product_links=(
                    "a.product-card-link, a[href*='/product/'], .product-card a[href], "
                    "[class*='product-item'] a[href], [class*='product'] a[href*='/product']"
                ),
                variant_container=".variant-selector, .shade-list, [class*='variant'], [class*='swatch']",
                variant_options=(
                    ".variant-item, [class*='variant'] button, [class*='swatch'] button, "
                    "select[name*='variant'] option"
                ),
                image_elements=(
                    ".product-gallery img, .product-media img, .product-detail img, "
                    "[class*='product-gallery'] img, [class*='product-image'] img, "
                    "[class*='product'] [class*='gallery'] img, [class*='product'] .swiper-slide img"
                ),
                next_page="a[rel='next'], .pagination a.next, button[aria-label*='Next']",
            ),
        ),
        SourceConfig(
            id="sociolla",
            name="Sociolla",
            base_url="https://www.sociolla.com/",
            search_url_template="https://www.sociolla.com/search?q={query}",
            enabled=True,
            priority=4,
            badge_color="#B83254",
            notes="Sumber katalog kecantikan dengan foto packshot bersih dan shade swatch lengkap.",
            selectors=SelectorConfig(
                product_name="h1.product-name, h1[class*='product'], [data-testid='product-name'], .product-detail h1, h1",
                product_links=(
                    "a.product-card-link, a[href*='/p/'], [class*='product-card'] a[href], "
                    ".product-item a[href], [data-testid*='product'] a[href]"
                ),
                variant_container=".shade-list, .variant-list, [class*='shade'], [class*='variant']",
                variant_options=(
                    ".shade-item, [class*='shade'] button, [class*='shade'] li, "
                    "[class*='variant'] button, [class*='swatch'] button, "
                    "select[name*='shade'] option, select[name*='variant'] option"
                ),
                image_elements=(
                    ".product-gallery img, .product-image img, [class*='product-gallery'] img, "
                    "[class*='product-image'] img, [class*='gallery'] img, [class*='carousel'] img, .swiper-slide img"
                ),
                next_page="a[rel='next'], [class*='pagination'] .next a, button[aria-label*='Next']",
            ),
        ),
        SourceConfig(
            id="watsons",
            name="Watsons Indonesia",
            base_url="https://www.watsons.co.id/",
            search_url_template="https://www.watsons.co.id/search?text={query}",
            enabled=True,
            priority=5,
            badge_color="#0F766E",
            notes="Sumber kelima untuk skincare, personal care, dan kosmetik drugstore Indonesia.",
            selectors=SelectorConfig(
                product_name="h1.product-name, .product-name h1, h1[class*='title'], h1",
                product_links=(
                    "a.productName, a[href*='/p/'], .product-item a[href], "
                    "e2-product-tile a[href], [class*='product'] a[href*='/p/']"
                ),
                variant_container=".variant-list, .swatch-list, [class*='variant'], [class*='size']",
                variant_options=(
                    ".variant-item, [class*='swatch'] button, [class*='variant'] button, "
                    "[class*='variant'] a, select[name*='variant'] option"
                ),
                image_elements=(
                    ".product-gallery img, .product-image-gallery img, [class*='product-gallery'] img, "
                    "[class*='product-image'] img, .swiper-slide img, [class*='gallery'] img"
                ),
                next_page="a[rel='next'], .pagination .next a, button[aria-label*='Next']",
            ),
        ),
    ]


def _resolve_readable_sources_path(config_path: Path) -> Path:
    if config_path == SOURCES_CONFIG_PATH and is_vercel_runtime() and TMP_SOURCES_CONFIG_PATH.exists():
        return TMP_SOURCES_CONFIG_PATH
    return config_path


def load_sources(config_path: Path = SOURCES_CONFIG_PATH) -> list[SourceConfig]:
    """Load persisted source definitions or initialize defaults."""
    read_path = _resolve_readable_sources_path(config_path)
    if read_path.exists():
        try:
            raw = json.loads(read_path.read_text(encoding="utf-8"))
            items = [SourceConfig.model_validate(item) for item in raw]
            if items:
                items.sort(key=lambda s: s.priority)
                return items
        except Exception:
            pass
    defaults = default_sources()
    if not is_vercel_runtime() or config_path != SOURCES_CONFIG_PATH:
        try:
            save_sources(defaults, config_path=config_path)
        except OSError:
            pass
    return defaults


def save_sources(sources: list[SourceConfig], config_path: Path = SOURCES_CONFIG_PATH) -> list[SourceConfig]:
    """Persist ordered target sources to disk (falling back to /tmp on read-only Vercel)."""
    ordered = sorted(sources, key=lambda s: s.priority)
    for idx, src in enumerate(ordered, start=1):
        src.priority = idx
    payload = json.dumps([s.model_dump() for s in ordered], indent=2, ensure_ascii=False)
    target = TMP_SOURCES_CONFIG_PATH if (config_path == SOURCES_CONFIG_PATH and is_vercel_runtime()) else config_path
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload, encoding="utf-8")
    except OSError:
        TMP_SOURCES_CONFIG_PATH.write_text(payload, encoding="utf-8")
    return ordered


def reset_sources(config_path: Path = SOURCES_CONFIG_PATH) -> list[SourceConfig]:
    """Restore built-in Sociolla, Watsons, and BeautyHaul definitions."""
    return save_sources(default_sources(), config_path=config_path)


class CatalogItemInput(BaseModel):
    """Single catalog row queued for multi-source HD image lookup."""

    item_id: str = ""
    id: str = ""
    sku: str = ""
    brand: str = ""
    raw_brand: str | None = None
    product_name: str
    product_status: str = ""
    kategori: str = ""
    deskripsi: str = ""
    kandungan: str = ""
    cara_pakai: str = ""
    variant: str = "Default"
    old_image_url: str = ""
    existing_photos: list[str] = Field(default_factory=list)
    search_query: str = ""


class ExtraWorkbookSheet(BaseModel):
    """Preserved auxiliary worksheet from an uploaded system Excel file."""

    name: str
    rows: list[list[str]] = Field(default_factory=list)


class CatalogJobConfig(BaseModel):
    """Execution configuration for a Beauty Catalog HD Cover Updater batch job."""

    items: list[CatalogItemInput] = Field(min_length=1)
    search_mode: Literal["priority_fallback", "all_sources"] = "priority_fallback"
    source_ids: list[str] = Field(default_factory=list)
    delay_seconds: float = Field(default=1.5, ge=0.0, le=30.0)
    concurrency: int = Field(default=1, ge=1, le=4)
    min_hd_px: int = Field(default=500, ge=100, le=2000)
    max_images_per_source: int = Field(default=6, ge=1, le=20)
    headless: bool = True
    scrape_variants: bool = True
    timeout_ms: int = Field(default=30000, ge=5000, le=120000)
    sheet_name: str = "Informasi Penjualan"
    extra_sheets: list[ExtraWorkbookSheet] = Field(default_factory=list)


class ScrapeConfig(BaseModel):
    """Legacy single-URL scraper configuration (kept for CLI scrape.py compatibility)."""

    target_url: str = Field(
        default="https://www.sociolla.com/",
        description="URL target e-commerce (halaman produk, kategori, atau pencarian)",
    )
    preset_id: str = Field(default="sociolla", description="ID profil preset yang digunakan")
    page_mode: Literal["auto", "product", "listing"] = Field(
        default="auto",
        description="Mode halaman: auto, product (detail produk), atau listing (kategori/pencarian)",
    )
    selectors: SelectorConfig = Field(default_factory=SelectorConfig)
    max_pages: int = Field(default=2, ge=1, le=50)
    max_products: int = Field(default=10, ge=1, le=200)
    delay_seconds: float = Field(default=1.5, ge=0.0, le=30.0)
    headless: bool = Field(default=True)
    scrape_variants: bool = Field(default=True)
    max_variants_per_product: int = Field(default=20, ge=1, le=100)
    timeout_ms: int = Field(default=30000, ge=5000, le=120000)

    @field_validator("target_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("URL target tidak boleh kosong.")
        if not cleaned.startswith(("http://", "https://", "file://")):
            cleaned = f"https://{cleaned}"
        return cleaned


class PresetProfile(BaseModel):
    """Reusable scraper preset for a target e-commerce platform."""

    id: str
    name: str
    default_url: str
    description: str
    notes: str
    page_mode: Literal["auto", "product", "listing"] = "auto"
    selectors: SelectorConfig


PRESET_PROFILES: dict[str, PresetProfile] = {
    src.id: PresetProfile(
        id=src.id,
        name=src.name,
        default_url=src.base_url,
        description=src.notes,
        notes=f"Template pencarian: {src.search_url_template}",
        page_mode="auto",
        selectors=src.selectors,
    )
    for src in default_sources()
}
PRESET_PROFILES["shopify"] = PresetProfile(
    id="shopify",
    name="Shopify Storefront",
    default_url="https://www.sociolla.com/",
    description="Preset untuk toko berbasis Shopify (Dawn, Debut, dan tema modern Shopify).",
    notes="Ganti URL target dengan link koleksi atau halaman /products/ dari toko Shopify.",
    page_mode="auto",
    selectors=SelectorConfig(
        product_name=".product__title h1, h1.product-single__title, .product__title, h1",
        product_links="a.full-unstyled-link[href*='/products/'], a[href*='/products/']",
        variant_container="variant-radios, variant-selects, .product-form__input, .swatch",
        variant_options=(
            "variant-radios label, .product-form__input input[type='radio'] + label, "
            ".swatch-element, variant-selects select option, select[name*='options'] option"
        ),
        image_elements=(
            ".product__media img, .product__media-list img, "
            ".product-single__photo img, .media-gallery img, main img"
        ),
        next_page="a.pagination__item--prev + a, a[rel='next'], .pagination a[aria-label*='Next']",
    ),
)
PRESET_PROFILES["custom"] = PresetProfile(
    id="custom",
    name="Custom CSS / XPath",
    default_url="https://www.sociolla.com/",
    description="Konfigurasi selector CSS atau XPath bebas sesuai struktur HTML target.",
    notes="Gunakan awalan '//' atau 'xpath=' untuk selector XPath.",
    page_mode="product",
    selectors=SelectorConfig(),
)


def get_presets() -> list[PresetProfile]:
    """Return all available presets in display order."""
    return list(PRESET_PROFILES.values())


def get_preset(preset_id: str) -> PresetProfile:
    """Look up a preset profile by ID, falling back to custom."""
    return PRESET_PROFILES.get(preset_id, PRESET_PROFILES["custom"])
