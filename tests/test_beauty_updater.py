"""Tests for Smart Query Cleaner, Catalog Import, Image 1:1/ZIP, Multi-Source Scraper & Excel Export."""

from __future__ import annotations

import io
import sys
import types
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from PIL import Image

from backend.catalog_io import (
    SYSTEM_EXPORT_COLUMNS,
    build_sample_catalog_items,
    parse_catalog_bytes,
    parse_catalog_workbook,
    write_sample_catalog_excel,
)
from backend.config import CatalogItemInput, CatalogJobConfig, SelectorConfig, SourceConfig
from backend.exporter import build_catalog_export_dataframe, export_catalog_to_excel
from backend.image_tools import (
    build_images_zip,
    convert_to_square_1080,
    inspect_image_info,
    is_white_background,
    remove_background_to_white,
)
from backend.multi_scraper import MultiSourceCatalogScraper
from backend.query_cleaner import clean_product_query
from backend.url_utils import is_relevant_product_image
from tests.fixtures.mock_beauty_sources import (
    IMG_1000,
    IMG_800_TRANSPARENT,
    IMG_WHITE_900,
    MockBeautySourcesServer,
)


def test_smart_query_cleaner_marketplace_titles():
    res1 = clean_product_query(
        brand="OVALE",
        product_name="OVALE Facial Lotion - Pembersih Wajah 200ml / 100ml / 60ml / Toner Wajah / Bengkoang / Lemon - BENGKUANG,200ml",
    )
    assert res1.query == "Ovale Facial Lotion Bengkoang 200ml"

    res2 = clean_product_query(
        brand="OMG",
        product_name="OMG Oh My Glam Matte Kiss 34 3.5g Shade 1-15 / Lip Cream Tahan Lama - 13 LATTE",
    )
    assert res2.query == "OMG Matte Kiss 13 Latte"

    res3 = clean_product_query(
        brand="WARDAH",
        product_name="[BPOM] WARDAH UV Shield Essential Sunscreen Gel SPF 35 PA+++ 40ml / 80ml - 40ml ORIGINAL",
        variant="40ml",
    )
    assert res3.query == "Wardah UV Shield Essential Sunscreen Gel SPF 35 PA+++ 40ml"


def test_catalog_excel_and_csv_import(tmp_path: Path):
    xlsx_path = write_sample_catalog_excel(tmp_path / "sample.xlsx")
    items_xlsx = parse_catalog_bytes(xlsx_path.read_bytes(), "sample.xlsx")
    assert len(items_xlsx) == 5
    assert items_xlsx[0]["sku"] == "BK-001"
    assert items_xlsx[0]["search_query"] == "Ovale Facial Lotion Bengkoang 200ml"

    csv_content = (
        "SKU / ID,Brand,Nama Produk,Varian,URL Foto Lama\n"
        "SKU-99,EMINA,[ORI] EMINA Bright Stuff Face Wash 100ml / 50ml - 100ml,100ml,https://beautykendari.id/old.jpg\n"
    ).encode("utf-8")
    items_csv = parse_catalog_bytes(csv_content, "katalog.csv")
    assert len(items_csv) == 1
    assert items_csv[0]["sku"] == "SKU-99"
    assert "Emina Bright Stuff Face Wash 100ml" == items_csv[0]["search_query"]


def test_convert_to_square_1080_white_bg_jpg_and_webp():
    jpg_bytes = convert_to_square_1080(IMG_800_TRANSPARENT, output_format="JPG")
    with Image.open(io.BytesIO(jpg_bytes)) as img:
        assert img.size == (1080, 1080)
        assert img.format == "JPEG"
        # Top-left corner padding must be pure white (255, 255, 255)
        assert img.getpixel((2, 2)) == (255, 255, 255)

    webp_bytes = convert_to_square_1080(IMG_800_TRANSPARENT, output_format="WEBP")
    with Image.open(io.BytesIO(webp_bytes)) as img_w:
        assert img_w.size == (1080, 1080)
        assert img_w.format == "WEBP"


def test_white_background_detection_and_rembg_cutout(monkeypatch):
    # Pure white 4 corners (RGB >= 240) -> True
    assert is_white_background(IMG_WHITE_900) is True
    # Colored studio background (157, 43, 72) -> False
    assert is_white_background(IMG_1000) is False

    # Missing rembg raises clear actionable RuntimeError when processing non-white image
    monkeypatch.setitem(sys.modules, "rembg", None)
    with pytest.raises(RuntimeError, match="rembg"):
        remove_background_to_white(IMG_1000)

    # Mock rembg.remove returning RGBA foreground cutout with transparent corners
    fake_rembg = types.ModuleType("rembg")

    def _fake_remove(data: bytes) -> bytes:
        fg = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        for x in range(60, 140):
            for y in range(40, 160):
                fg.putpixel((x, y), (184, 50, 84, 255))
        buf = io.BytesIO()
        fg.save(buf, format="PNG")
        return buf.getvalue()

    fake_rembg.remove = _fake_remove  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rembg", fake_rembg)

    out_bytes = remove_background_to_white(IMG_1000)
    assert is_white_background(out_bytes) is True
    with Image.open(io.BytesIO(out_bytes)) as result_img:
        assert result_img.getpixel((5, 5)) == (255, 255, 255)
        assert result_img.getpixel((100, 100)) == (184, 50, 84)


def test_export_catalog_excel_columns_and_summary(tmp_path: Path):
    items = [
        {
            "id": "4bd3c9e3-e505-450e-8e0e-ffd3a1015e50",
            "sku": "4001010020028",
            "product_name": "OVALE Facial Lotion",
            "product_status": "aktif",
            "kategori": "Skincare / Face Care / Face Cleanser",
            "raw_brand": "Ovale",
            "brand": "Ovale",
            "deskripsi": "Pembersih wajah",
            "kandungan": "Ekstrak Bengkoang",
            "cara_pakai": "Usapkan dengan kapas",
            "existing_photos": ["https://old.example.com/ovale.webp", "", "", "", "", "", "", "", "", ""],
            "selected_source_name": "Watsons Indonesia",
            "selected_cover_url": "https://cdn.example.com/ovale-cover.jpg",
            "selected_gallery_urls": ["https://cdn.example.com/ovale-2.jpg", "https://cdn.example.com/ovale-3.jpg"],
        },
        {
            "id": "cc2a6aae-7e3b-482a-84eb-e6dd8e1d3007",
            "sku": "1002030030369",
            "product_name": "OMG Matte Kiss",
            "product_status": "aktif",
            "kategori": "Makeup / Lip MU / Lip Cream",
            "raw_brand": "",
            "brand": "OMG",
            "deskripsi": "Lip cream matte",
            "kandungan": "",
            "cara_pakai": "",
            "existing_photos": ["https://old.example.com/omg-keep.webp", "https://old.example.com/omg-2.webp"],
            "selected_source_name": "-",
            "selected_cover_url": "",
            "selected_gallery_urls": [],
        },
    ]
    df, max_imgs = build_catalog_export_dataframe(items)
    assert max_imgs == 3
    assert list(df.columns) == list(SYSTEM_EXPORT_COLUMNS)

    out_xlsx = tmp_path / "out_catalog.xlsx"
    export_catalog_to_excel(out_xlsx, items, {"search_mode": "priority_fallback", "status": "completed"})
    wb = load_workbook(out_xlsx)
    assert wb.sheetnames == ["Informasi Penjualan", "Panduan Pengisian"]
    ws = wb["Informasi Penjualan"]
    headers = [ws.cell(row=1, column=c).value for c in range(1, 20)]
    assert headers == list(SYSTEM_EXPORT_COLUMNS)
    # Row 2: updated with new cover & gallery, preserving metadata
    assert ws.cell(row=2, column=1).value == "4bd3c9e3-e505-450e-8e0e-ffd3a1015e50"
    assert str(ws.cell(row=2, column=2).value) == "4001010020028"
    assert ws.cell(row=2, column=6).value == "Ovale"
    assert ws.cell(row=2, column=7).value == "Pembersih wajah"
    assert ws.cell(row=2, column=10).value == "https://cdn.example.com/ovale-cover.jpg"
    assert ws.cell(row=2, column=11).value == "https://cdn.example.com/ovale-2.jpg"
    assert ws.cell(row=2, column=12).value == "https://cdn.example.com/ovale-3.jpg"
    assert ws.cell(row=2, column=13).value in (None, "")
    # Row 3: skipped item preserves existing store photos and blank brand
    assert ws.cell(row=3, column=6).value in (None, "")
    assert ws.cell(row=3, column=10).value == "https://old.example.com/omg-keep.webp"
    assert ws.cell(row=3, column=11).value == "https://old.example.com/omg-2.webp"


def test_system_excel_roundtrip_preserves_sheets_and_numeric_sku(tmp_path: Path):
    src_xlsx = tmp_path / "system_export.xlsx"
    wb_in = Workbook()
    ws_prod = wb_in.active
    ws_prod.title = "Informasi Penjualan"
    ws_prod.append(list(SYSTEM_EXPORT_COLUMNS))
    ws_prod.append([
        "4bd3c9e3-e505-450e-8e0e-ffd3a1015e50",
        4001010020028,
        "(Beli 1 Gratis 1) MamyPoko Wipes Tisu Basah Regular ANTISEPTIK 48 Non Perfume",
        "aktif",
        "Baby Care / Baby Cotton / Baby Wipes",
        "MamyPoko",
        "Tisu basah antiseptik",
        "Water, Benzalkonium",
        "Usapkan lembut",
        "https://lihofquspnjncgbiobyw.supabase.co/storage/v1/object/public/catalog/legacy/eca8e8a9526d91a9371ecde8.webp",
        "https://lihofquspnjncgbiobyw.supabase.co/storage/v1/object/public/catalog/legacy/second.webp",
        *["" for _ in range(8)],
    ])

    ws_guide = wb_in.create_sheet("Panduan")
    ws_guide.append(["Cara mengisi file informasi penjualan"])
    ws_kat = wb_in.create_sheet("kategori")
    ws_kat.append(["kategori"])
    ws_kat.append(["Baby Care / Baby Cotton / Baby Wipes"])
    ws_brand = wb_in.create_sheet("brand")
    ws_brand.append(["brand"])
    ws_brand.append(["MamyPoko"])
    wb_in.save(src_xlsx)

    parsed = parse_catalog_workbook(src_xlsx.read_bytes(), "system_export.xlsx")
    assert parsed["sheet_name"] == "Informasi Penjualan"
    assert [s["name"] for s in parsed["extra_sheets"]] == ["Panduan", "kategori", "brand"]
    assert len(parsed["items"]) == 1

    item = parsed["items"][0]
    assert item["id"] == "4bd3c9e3-e505-450e-8e0e-ffd3a1015e50"
    assert item["sku"] == "4001010020028"
    assert item["product_status"] == "aktif"
    assert item["kategori"] == "Baby Care / Baby Cotton / Baby Wipes"
    assert item["raw_brand"] == "MamyPoko"
    assert item["deskripsi"] == "Tisu basah antiseptik"
    assert item["old_image_url"].endswith("eca8e8a9526d91a9371ecde8.webp")
    assert len(item["existing_photos"]) == 10

    # Simulate HD cover update and export back
    item["selected_cover_url"] = "https://cdn.sociolla.com/mamypoko-hd.jpg"
    item["selected_gallery_urls"] = ["https://cdn.sociolla.com/mamypoko-2.jpg"]

    out_xlsx = tmp_path / "system_updated.xlsx"
    export_catalog_to_excel(
        out_xlsx,
        [item],
        sheet_name=parsed["sheet_name"],
        extra_sheets=parsed["extra_sheets"],
    )
    wb_out = load_workbook(out_xlsx)
    assert wb_out.sheetnames == ["Informasi Penjualan", "Panduan", "kategori", "brand"]
    ws_out = wb_out["Informasi Penjualan"]
    assert [ws_out.cell(row=1, column=c).value for c in range(1, 20)] == list(SYSTEM_EXPORT_COLUMNS)
    assert ws_out.cell(row=2, column=1).value == "4bd3c9e3-e505-450e-8e0e-ffd3a1015e50"
    assert ws_out.cell(row=2, column=2).value == "4001010020028"
    assert ws_out.cell(row=2, column=10).value == "https://cdn.sociolla.com/mamypoko-hd.jpg"
    assert ws_out.cell(row=2, column=11).value == "https://cdn.sociolla.com/mamypoko-2.jpg"
    assert wb_out["kategori"].cell(row=2, column=1).value == "Baby Care / Baby Cotton / Baby Wipes"
    assert wb_out["brand"].cell(row=2, column=1).value == "MamyPoko"


@pytest.mark.asyncio
async def test_multi_source_priority_fallback_and_all_sources_e2e(tmp_path: Path):
    with MockBeautySourcesServer() as mock_srv:
        sources = [
            SourceConfig(
                id="sociolla",
                name="Sociolla",
                base_url=mock_srv.base_url,
                search_url_template=f"{mock_srv.base_url}/sociolla/search?q={{query}}",
                priority=1,
                selectors=SelectorConfig(
                    product_links="a.product-card-link",
                    product_name="h1.product-name",
                    variant_options=".shade-item",
                    image_elements=".product-gallery img",
                ),
            ),
            SourceConfig(
                id="watsons",
                name="Watsons Indonesia",
                base_url=mock_srv.base_url,
                search_url_template=f"{mock_srv.base_url}/watsons/search?text={{query}}",
                priority=2,
                selectors=SelectorConfig(
                    product_links="a.productName",
                    product_name="h1.product-name",
                    image_elements=".product-gallery img",
                ),
            ),
            SourceConfig(
                id="beautyhaul",
                name="BeautyHaul",
                base_url=mock_srv.base_url,
                search_url_template=f"{mock_srv.base_url}/beautyhaul/search?q={{query}}",
                priority=3,
                selectors=SelectorConfig(
                    product_links="a.product-card-link",
                    product_name="h1.product-title",
                    image_elements=".product-gallery img",
                ),
            ),
        ]

        sample_inputs = [
            CatalogItemInput(
                item_id="it1",
                sku="BK-001",
                brand="OVALE",
                product_name="OVALE Facial Lotion - Bengkoang 200ml",
                variant="Bengkoang 200ml",
                old_image_url=f"{mock_srv.base_url}/img/ovale_old250.png",
                search_query="Ovale Facial Lotion Bengkoang 200ml",
            ),
            CatalogItemInput(
                item_id="it2",
                sku="BK-002",
                brand="OMG",
                product_name="OMG Matte Kiss - 13 LATTE",
                variant="13 Latte",
                old_image_url=f"{mock_srv.base_url}/img/omg_old250.png",
                search_query="OMG Matte Kiss 13 Latte",
            ),
        ]

        # 1. Priority & Fallback mode:
        # Ovale on Sociolla is only 300px -> automatically falls back to Watsons (1000px/1080px)!
        # OMG on Sociolla is 1080px HD -> stops at Sociolla without hitting Watsons/BeautyHaul.
        cfg_prio = CatalogJobConfig(
            items=sample_inputs,
            search_mode="priority_fallback",
            delay_seconds=0.0,
            min_hd_px=500,
            headless=True,
        )
        res_prio = await MultiSourceCatalogScraper(config=cfg_prio, sources=sources).run()
        assert len(res_prio) == 2

        ovale = res_prio[0]
        assert ovale["status"] == "found_hd"
        assert ovale["old_width"] == 250
        assert ovale["selected_source_name"] == "Watsons Indonesia"
        # >=800px White BG photo must automatically rank #1 ahead of colored 1080px image
        assert "ovale_hd900_white900.png" in ovale["selected_cover_url"]
        assert ovale["selected_gallery_urls"] == []
        assert ovale["candidates"][0]["is_white_bg"] is True
        assert any(c["source_id"] == "watsons" and c["is_hd"] for c in ovale["candidates"])

        omg = res_prio[1]
        assert omg["status"] == "found_hd"
        assert omg["selected_source_name"] == "Sociolla"
        assert omg["selected_gallery_urls"] == []
        assert [a["source_id"] for a in omg["source_attempts"]] == ["sociolla"]

        # 2. All Sources mode: compares candidates from Sociolla, Watsons, and BeautyHaul
        cfg_all = CatalogJobConfig(
            items=[sample_inputs[1]],
            search_mode="all_sources",
            delay_seconds=0.0,
            min_hd_px=500,
            headless=True,
        )
        res_all = await MultiSourceCatalogScraper(config=cfg_all, sources=sources).run()
        source_ids_found = {c["source_id"] for c in res_all[0]["candidates"]}
        assert source_ids_found == {"sociolla", "watsons", "beautyhaul"}

        # 3. Bulk ZIP download with 1:1 1080x1080 conversion (skips items with no selected photos)
        skipped_item = {
            "sku": "BK-SKIP",
            "product_name": "Skipped Product",
            "selected_cover_url": "",
            "selected_gallery_urls": [],
        }
        zip_path, manifest = await build_images_zip(
            items=[*res_prio, skipped_item],
            output_zip_path=tmp_path / "covers.zip",
            convert_square=True,
            image_format="JPG",
        )
        assert zip_path.exists()
        assert len(manifest) == 2
        assert not any(m["SKU"] == "BK-SKIP" for m in manifest)
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            assert "manifest.csv" in names
            jpg_files = [n for n in names if n.endswith(".jpg")]
            assert any(n.startswith("BK-001_") for n in jpg_files)
            with Image.open(io.BytesIO(zf.read(jpg_files[0]))) as zimg:
                assert zimg.size == (1080, 1080)
                assert zimg.format == "JPEG"


def test_api_upload_and_export_system_excel_format(tmp_path: Path):
    from fastapi.testclient import TestClient
    from backend.app import app

    src_xlsx = tmp_path / "admin_export.xlsx"
    wb_in = Workbook()
    ws_prod = wb_in.active
    ws_prod.title = "Informasi Penjualan"
    ws_prod.append(list(SYSTEM_EXPORT_COLUMNS))
    ws_prod.append([
        "cc2a6aae-7e3b-482a-84eb-e6dd8e1d3007",
        "1002030030369",
        "[Azarine x Red Velvet] Chic to Cheek Blush Powder 25 5.2 gr",
        "aktif",
        "Makeup / Face MU / Blush On",
        "Azarine",
        "",
        "",
        "",
        "https://lihofquspnjncgbiobyw.supabase.co/storage/v1/object/public/catalog/legacy/49df0e70d07155819f986486.webp",
        *["" for _ in range(9)],
    ])
    ws_kat = wb_in.create_sheet("kategori")
    ws_kat.append(["kategori"])
    ws_kat.append(["Makeup / Face MU / Blush On"])
    wb_in.save(src_xlsx)

    client = TestClient(app)
    up_resp = client.post(
        "/api/catalog/upload",
        files={"file": ("admin_export.xlsx", src_xlsx.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert up_resp.status_code == 200
    up_data = up_resp.json()
    assert up_data["sheet_name"] == "Informasi Penjualan"
    assert len(up_data["extra_sheets"]) == 1
    assert up_data["extra_sheets"][0]["name"] == "kategori"
    assert len(up_data["items"]) == 1

    item = up_data["items"][0]
    item["selected_cover_url"] = "https://cdn.sociolla.com/azarine-blush-hd.jpg"
    item["selected_gallery_urls"] = ["https://cdn.sociolla.com/azarine-blush-2.jpg"]

    exp_resp = client.post(
        "/api/export-catalog",
        json={
            "items": [item],
            "search_mode": "priority_fallback",
            "sheet_name": up_data["sheet_name"],
            "extra_sheets": up_data["extra_sheets"],
        },
    )
    assert exp_resp.status_code == 200
    wb_out = load_workbook(io.BytesIO(exp_resp.content))
    assert wb_out.sheetnames == ["Informasi Penjualan", "kategori"]
    ws_out = wb_out["Informasi Penjualan"]
    assert [ws_out.cell(row=1, column=c).value for c in range(1, 20)] == list(SYSTEM_EXPORT_COLUMNS)
    assert ws_out.cell(row=2, column=1).value == "cc2a6aae-7e3b-482a-84eb-e6dd8e1d3007"
    assert ws_out.cell(row=2, column=10).value == "https://cdn.sociolla.com/azarine-blush-hd.jpg"
    assert ws_out.cell(row=2, column=11).value == "https://cdn.sociolla.com/azarine-blush-2.jpg"


def test_reject_flat_ui_icons_and_category_icon_urls():
    from PIL import ImageDraw

    # 1. Simulate a 300x300 flat blue line-art category icon on white background
    icon_img = Image.new("RGB", (300, 300), (255, 255, 255))
    draw = ImageDraw.Draw(icon_img)
    draw.rounded_rectangle((70, 50, 230, 250), radius=30, outline=(25, 110, 220), width=16)
    draw.ellipse((110, 110, 190, 190), outline=(25, 110, 220), width=14)
    icon_buf = io.BytesIO()
    icon_img.save(icon_buf, format="PNG")
    icon_info = inspect_image_info(icon_buf.getvalue())
    assert icon_info is not None
    assert icon_info["is_white_bg"] is True
    assert icon_info["is_flat_icon"] is True

    # 2. Simulate a 300x300 rich multi-tone product image (should NOT be flagged as flat icon)
    photo_img = Image.new("RGB", (300, 300), (255, 255, 255))
    for y in range(60, 240):
        for x in range(80, 220):
            photo_img.putpixel((x, y), ((x * 3) % 255, (y * 5) % 255, ((x + y) * 7) % 255))
    photo_buf = io.BytesIO()
    photo_img.save(photo_buf, format="PNG")
    photo_info = inspect_image_info(photo_buf.getvalue())
    assert photo_info is not None
    assert photo_info["is_flat_icon"] is False

    # 3. URL filter rejects category/menu/USP icons
    assert is_relevant_product_image("https://cdn.beautyhaul.com/assets/category-icon/skincare.png") is False
    assert is_relevant_product_image("https://cdn.beautyhaul.com/icon/bath-body.png") is False
    assert is_relevant_product_image("https://cdn.beautyhaul.com/products/serum-packshot.webp") is True
