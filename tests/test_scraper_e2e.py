"""End-to-end Playwright scraper tests against the local mock e-commerce store."""

import pytest

from backend.config import ScrapeConfig, SelectorConfig
from backend.scraper import ProductImageScraper
from tests.fixtures.mock_store import MockEcommerceServer


@pytest.mark.asyncio
async def test_scrape_listing_pagination_and_variants_e2e():
    with MockEcommerceServer() as store:
        config = ScrapeConfig(
            target_url=f"{store.base_url}/category",
            preset_id="sociolla",
            page_mode="listing",
            max_pages=2,
            max_products=5,
            delay_seconds=0.0,
            headless=True,
            scrape_variants=True,
            selectors=SelectorConfig(
                product_name="h1.product-name",
                product_links="a.product-card-link",
                variant_container=".shade-list",
                variant_options=".shade-item, select[name='variant_size'] option",
                image_elements=".product-gallery img",
                next_page="a[rel='next']",
            ),
        )
        scraper = ProductImageScraper(config=config)
        result = await scraper.run()

    assert result.pages_crawled == 2
    assert result.visited_products == 3
    assert len(result.rows) == 5  # Velvet Lip Matte (2 shades) + Hydrating Serum (1 default) + Sunscreen (2 sizes)

    by_key = {(r["product_name"], r["variant"]): r["image_urls"] for r in result.rows}

    rose = by_key[("Velvet Lip Matte", "01 Roseberry")]
    assert f"{store.base_url}/img/roseberry-front.jpg?w=1200" in rose
    assert f"{store.base_url}/img/roseberry-swatch-full.jpg" in rose
    assert all("icon-halal" not in u and "logo" not in u for u in rose)

    terra = by_key[("Velvet Lip Matte", "02 Terracotta")]
    assert len(terra) == 3
    assert f"{store.base_url}/img/terracotta-pack.jpg" in terra

    serum = by_key[("Hydrating Serum", "Default")]
    assert serum == [f"{store.base_url}/img/serum-zoom-2000.jpg"]

    ss_50 = by_key[("Sunscreen Gel SPF50", "50 ml")]
    assert ss_50 == [f"{store.base_url}/img/sunscreen-50ml.jpg"]


@pytest.mark.asyncio
async def test_scrape_with_xpath_selectors():
    with MockEcommerceServer() as store:
        config = ScrapeConfig(
            target_url=f"{store.base_url}/p/hydrating-serum",
            preset_id="custom",
            page_mode="product",
            delay_seconds=0.0,
            headless=True,
            scrape_variants=False,
            selectors=SelectorConfig(
                product_name="//h1[@class='product-name']",
                image_elements="xpath=//div[@class='product-gallery']//img",
            ),
        )
        result = await ProductImageScraper(config=config).run()

    assert len(result.rows) == 1
    assert result.rows[0]["product_name"] == "Hydrating Serum"
    assert result.rows[0]["variant"] == "Default"
    assert result.rows[0]["image_urls"] == [f"{store.base_url}/img/serum-zoom-2000.jpg"]
