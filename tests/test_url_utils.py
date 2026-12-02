"""Unit tests for URL extraction, srcset ranking, filtering, and deduplication."""

from backend.url_utils import (
    deduplicate_image_urls,
    is_relevant_product_image,
    pick_best_from_srcset,
    select_best_candidate_from_attrs,
)


def test_pick_best_from_srcset_width_and_density():
    srcset_w = (
        "https://cdn.example.com/a-300.jpg 300w, "
        "https://cdn.example.com/a-1200.jpg 1200w, "
        "https://cdn.example.com/a-600.jpg 600w"
    )
    assert pick_best_from_srcset(srcset_w) == "https://cdn.example.com/a-1200.jpg"

    srcset_x = "/img/b-1x.jpg 1x, /img/b-3x.jpg 3x, /img/b-2x.jpg 2x"
    assert pick_best_from_srcset(srcset_x, base_url="https://shop.test/p/1") == "https://shop.test/img/b-3x.jpg"


def test_filter_irrelevant_icons_logos_and_svgs():
    assert not is_relevant_product_image("https://cdn.example.com/assets/brand-logo.png")
    assert not is_relevant_product_image("https://cdn.example.com/icons/visa.svg")
    assert not is_relevant_product_image("data:image/svg+xml;base64,PHN2Zz4=")
    assert not is_relevant_product_image("https://cdn.example.com/thumb.jpg", width=24, height=24)
    assert is_relevant_product_image("https://cdn.example.com/products/lipstick-01.jpg", width=800, height=800)


def test_deduplicate_prefers_higher_res_query_variant():
    urls = [
        "https://cdn.example.com/lip.jpg?w=300",
        "https://cdn.example.com/lip.jpg?w=1200",
        "https://cdn.example.com/lip-2.jpg",
        "https://cdn.example.com/lip-2.jpg#zoom",
    ]
    deduped = deduplicate_image_urls(urls)
    assert deduped == [
        "https://cdn.example.com/lip.jpg?w=1200",
        "https://cdn.example.com/lip-2.jpg",
    ]


def test_select_best_candidate_priority():
    attrs = {
        "data-zoom-image": "/zoom/prod.jpg",
        "srcset": "/med/prod.jpg 600w, /lg/prod.jpg 1000w",
        "src": "/sm/prod.jpg",
    }
    candidates = select_best_candidate_from_attrs(attrs, base_url="https://store.test")
    assert candidates[0] == "https://store.test/zoom/prod.jpg"
    assert "https://store.test/lg/prod.jpg" in candidates
