"""Full-stack integration tests for Beauty Catalog HD Cover Updater UI, API, and CLI scrape.py."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import httpx
import pytest
import uvicorn
from openpyxl import load_workbook
from playwright.async_api import async_playwright

from backend.app import app
from backend.config import SelectorConfig, SourceConfig, reset_sources, save_sources
from backend.scraper import launch_chromium_resilient
from tests.fixtures.mock_beauty_sources import MockBeautySourcesServer
from tests.fixtures.mock_store import MockEcommerceServer


class RunningUvicorn:
    """Runs the FastAPI app on an ephemeral port for full-stack browser verification."""

    def __init__(self) -> None:
        import socket

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        sock.close()
        self.base_url = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> "RunningUvicorn":
        self.thread.start()
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                r = httpx.get(f"{self.base_url}/api/health", timeout=1.0)
                if r.status_code == 200:
                    return self
            except Exception:
                time.sleep(0.1)
        raise RuntimeError("Uvicorn server failed to start in time")

    def __exit__(self, exc_type, exc, tb) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


@pytest.mark.asyncio
async def test_beauty_catalog_updater_full_ui_clickthrough(tmp_path: Path):
    with MockBeautySourcesServer() as mock_srv, RunningUvicorn() as api:
        # Point configured sources temporarily to local mock Sociolla/Watsons/BeautyHaul servers
        save_sources(
            [
                SourceConfig(
                    id="sociolla",
                    name="Sociolla",
                    base_url=mock_srv.base_url,
                    search_url_template=f"{mock_srv.base_url}/sociolla/search?q={{query}}",
                    priority=1,
                    badge_color="#9D2B48",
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
                    badge_color="#0F766E",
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
                    badge_color="#1D4ED8",
                    selectors=SelectorConfig(
                        product_links="a.product-card-link",
                        product_name="h1.product-title",
                        image_elements=".product-gallery img",
                    ),
                ),
            ]
        )

        console_errors: list[str] = []
        page_errors: list[str] = []

        try:
            async with async_playwright() as pw:
                browser = await launch_chromium_resilient(pw, headless=True)
                context = await browser.new_context(viewport={"width": 1366, "height": 900})
                page = await context.new_page()
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                await page.goto(api.base_url, wait_until="networkidle")
                assert await page.locator("h1").inner_text() == "Beauty Catalog HD Cover Updater"
                assert await page.locator("#queue-empty-state").is_visible()
                assert await page.locator("#review-empty-state").is_visible()

                # Upload a 2-product CSV catalog via file input
                csv_file = tmp_path / "test_katalog.csv"
                csv_file.write_text(
                    "SKU / ID,Brand,Nama Produk,Varian,URL Foto Lama\n"
                    f"BK-001,OVALE,OVALE Facial Lotion - Pembersih Wajah 200ml / 100ml - BENGKUANG,200ml,Bengkoang 200ml,{mock_srv.base_url}/img/ovale_old250.png\n"
                    f"BK-002,OMG,OMG Oh My Glam Matte Kiss 34 3.5g Shade 1-15 / Lip Cream - 13 LATTE,13 Latte,{mock_srv.base_url}/img/omg_old250.png\n",
                    encoding="utf-8",
                )
                # Fix CSV quoting for first row with comma inside product name
                csv_file.write_text(
                    'SKU / ID,Brand,Nama Produk,Varian,URL Foto Lama\n'
                    f'BK-001,OVALE,"OVALE Facial Lotion - Pembersih Wajah 200ml / 100ml - BENGKUANG,200ml",Bengkoang 200ml,{mock_srv.base_url}/img/ovale_old250.png\n'
                    f'BK-002,OMG,"OMG Oh My Glam Matte Kiss 34 3.5g Shade 1-15 / Lip Cream - 13 LATTE",13 Latte,{mock_srv.base_url}/img/omg_old250.png\n',
                    encoding="utf-8",
                )
                await page.set_input_files("#catalog-file-input", str(csv_file))
                await page.wait_for_selector("#queue-table-wrap:not([hidden])")
                assert await page.locator("#queue-tbody tr").count() == 2

                # Check Smart Query Cleaner populated editable query
                first_query = await page.locator("#queue-tbody input.inline-query-input").first.input_value()
                assert first_query == "Ovale Facial Lotion Bengkoang 200ml"

                # Run in all_sources mode with delay 0
                await page.select_option("#search-mode-select", "all_sources")
                await page.fill("#delay-seconds", "0")
                await page.click("#start-job-btn")

                await page.wait_for_function(
                    "() => ['completed', 'failed'].includes(document.getElementById('global-status-pill').dataset.state)",
                    timeout=20000,
                )
                assert await page.locator("#global-status-pill").get_attribute("data-state") == "completed"
                assert await page.locator("#metric-processed").inner_text() == "2"
                assert await page.locator("#metric-covered").inner_text() == "2"
                assert await page.locator(".product-review-card").count() == 2
                assert await page.locator(".white-bg-badge").count() >= 1
                assert await page.locator("#zip-remove-bg-toggle").is_visible()

                # Gallery must NOT be auto-selected initially
                assert await page.locator(".gallery-check-label input:checked").count() == 0

                # Test picking a different cover + manual gallery toggle + cover toggle-off / skip SKU
                await page.locator(".btn-cover-select").nth(1).click()
                await page.locator(".gallery-check-label input:not(:disabled)").first.check()
                assert await page.locator(".gallery-check-label input:checked").count() == 1

                # Skip first SKU -> no photo selected, covered metric drops to 1, badge shows skipped
                await page.locator(".btn-skip-sku").first.click()
                assert await page.locator("#metric-covered").inner_text() == "1"
                assert await page.locator('.status-badge[data-status="skipped"]').count() == 1

                # Re-select cover on first SKU before export checks
                await page.locator(".btn-cover-select").first.click()
                assert await page.locator("#metric-covered").inner_text() == "2"

                await page.locator(".candidate-thumb-btn").first.click()
                assert await page.locator("#image-modal").evaluate("el => el.open") is True
                await page.keyboard.press("Escape")
                assert await page.locator("#image-modal").evaluate("el => el.open") is False

                # Test Source Editor Modal open & close
                await page.click("#add-source-btn")
                assert await page.locator("#source-modal").evaluate("el => el.open") is True
                await page.click("#source-modal-close-btn")
                assert await page.locator("#source-modal").evaluate("el => el.open") is False

                # Download Excel & verify exact system format columns
                async with page.expect_download() as dl_xlsx:
                    await page.click("#download-excel-btn")
                xlsx_dl = await dl_xlsx.value
                xlsx_out = tmp_path / xlsx_dl.suggested_filename
                await xlsx_dl.save_as(xlsx_out)
                wb = load_workbook(xlsx_out)
                assert wb.sheetnames == ["Informasi Penjualan", "Panduan Pengisian"]
                ws = wb["Informasi Penjualan"]
                assert ws.cell(row=1, column=1).value == "id"
                assert ws.cell(row=1, column=2).value == "sku"
                assert ws.cell(row=1, column=3).value == "nama"
                assert ws.cell(row=1, column=10).value == "foto_1_sampul"
                assert ws.cell(row=1, column=19).value == "foto_10"
                assert ws.max_row == 3

                # Download 1:1 1080x1080 ZIP & verify contents
                async with page.expect_download() as dl_zip:
                    await page.click("#download-zip-btn")
                zip_dl = await dl_zip.value
                zip_out = tmp_path / zip_dl.suggested_filename
                await zip_dl.save_as(zip_out)
                with zipfile.ZipFile(zip_out, "r") as zf:
                    assert "manifest.csv" in zf.namelist()
                    assert any(name.endswith(".jpg") for name in zf.namelist())

                # Responsive zero horizontal overflow checks
                for vp in ({"width": 1366, "height": 900}, {"width": 820, "height": 900}, {"width": 375, "height": 812}):
                    await page.set_viewport_size(vp)
                    overflow = await page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
                    assert overflow is False

                await browser.close()

            assert console_errors == []
            assert page_errors == []
        finally:
            reset_sources()


def test_cli_scrape_py(tmp_path: Path):
    out_xlsx = tmp_path / "cli_out.xlsx"
    with MockEcommerceServer() as store:
        proc = subprocess.run(
            [
                sys.executable,
                "scrape.py",
                "--url",
                f"{store.base_url}/p/velvet-lip-matte",
                "--preset",
                "sociolla",
                "--page-mode",
                "product",
                "--delay",
                "0",
                "--output",
                str(out_xlsx),
            ],
            cwd=str(Path(__file__).resolve().parent.parent),
            capture_output=True,
            text=True,
            timeout=30,
        )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert out_xlsx.exists()
    wb = load_workbook(out_xlsx)
    ws = wb["Hasil Gambar Produk"]
    assert ws.cell(row=1, column=1).value == "Nama Produk"
    assert ws.cell(row=1, column=5).value == "URL Gambar 3"
    assert ws.max_row == 3
