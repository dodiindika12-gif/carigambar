"""Tests for Vercel serverless compatibility, fast HTTP search, image proxy, Drive uploader, and team auth."""

from __future__ import annotations

import importlib
import io
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image

from backend import auth, drive_client, fast_search
from backend.app import app
from backend.catalog_io import SYSTEM_EXPORT_COLUMNS, parse_catalog_workbook
from backend.exporter import export_catalog_to_excel


def _make_jpeg_bytes(color=(255, 255, 255), size=(900, 900)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_vercel_entrypoint_imports_fastapi_app():
    mod = importlib.import_module("api.index")
    assert mod.app is app


def test_shopify_is_priority_one_source():
    with TestClient(app) as client:
        res = client.get("/api/sources")
        assert res.status_code == 200
        sources = res.json()["sources"]
        assert sources[0]["id"] == "shopify"
        assert sources[0]["priority"] == 1
        assert sources[1]["id"] == "guardian"


def test_team_password_auth_gate(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TEAM_ACCESS_PASSWORD", "rahasia-tim-123")
    monkeypatch.setenv("AUTH_SECRET", "unit-test-secret")

    with TestClient(app) as client:
        st = client.get("/api/auth/status").json()
        assert st == {"auth_required": True, "authenticated": False}

        # Protected API returns 401 before login
        denied = client.get("/api/sources")
        assert denied.status_code == 401

        # Wrong password fails
        bad_login = client.post("/api/auth/login", json={"password": "salah"})
        assert bad_login.status_code == 401

        # Valid password sets session cookie and unlocks APIs
        ok_login = client.post("/api/auth/login", json={"password": "rahasia-tim-123"})
        assert ok_login.status_code == 200
        assert client.get("/api/sources").status_code == 200

        # Logout locks again
        client.post("/api/auth/logout")
        assert client.get("/api/sources").status_code == 401

    assert auth.is_auth_required() is True
    monkeypatch.delenv("TEAM_ACCESS_PASSWORD", raising=False)
    monkeypatch.delenv("AUTH_SECRET", raising=False)


def test_image_proxy_rejects_private_ssrf_targets():
    with TestClient(app) as client:
        r_local = client.get("/api/image-proxy", params={"url": "http://127.0.0.1/secret.jpg"})
        assert r_local.status_code == 400

        r_meta = client.get("/api/image-proxy", params={"url": "http://169.254.169.254/latest/meta-data/"})
        assert r_meta.status_code == 400

        r_file = client.get("/api/image-proxy", params={"url": "file:///etc/passwd"})
        assert r_file.status_code == 400


@pytest.mark.asyncio
async def test_fast_sku_search_shopify_and_guardian_mocked():
    sample_jpg = _make_jpeg_bytes((255, 255, 255), (1000, 1000))
    fast_search._shopify_catalog_cache.clear()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "glad2glow.com/products.json" in url:
            if "page=1" in url:
                return httpx.Response(
                    200,
                    json={
                        "products": [
                            {
                                "title": "Glad2Glow Perfect Cover Cushion 11g",
                                "images": [{"src": "https://cdn.shopify.com/s/files/g2g-cushion-default.jpg"}],
                                "variants": [
                                    {
                                        "title": "04 Ginger",
                                        "featured_image": {"src": "https://cdn.shopify.com/s/files/g2g-cushion-04-ginger.jpg"},
                                    }
                                ],
                            }
                        ]
                    },
                )
            return httpx.Response(200, json={"products": []})
        if "guardianindonesia.co.id/graphql" in url:
            return httpx.Response(200, json={"data": {"products": {"items": []}}})
        if "beautyhaul.com" in url or "incidecoder.com" in url:
            return httpx.Response(404)
        if "cdn.shopify.com" in url:
            return httpx.Response(200, content=sample_jpg, headers={"content-type": "image/jpeg"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    with patch("backend.fast_search.httpx.AsyncClient", side_effect=patched_client):
        with TestClient(app) as client:
            resp = client.post(
                "/api/sku/search",
                json={
                    "item": {
                        "sku": "1002030050344",
                        "brand": "GLAD2GLOW",
                        "product_name": "G2G PERFECT COVER CUSHION - FULL 04 GINGER",
                        "variant": "04 GINGER",
                    },
                    "min_hd_px": 500,
                },
            )
            assert resp.status_code == 200
            data = resp.json()["item"]
            assert data["status"] == "found_hd"
            assert data["selected_cover_url"] == "https://cdn.shopify.com/s/files/g2g-cushion-04-ginger.jpg"
            assert data["candidates"][0]["is_white_bg"] is True


@pytest.mark.asyncio
async def test_google_drive_client_create_folder_and_upload(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid-test")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "csec-test")
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "rtok-test")
    drive_client._token_cache.update({"access_token": "", "expires_at": 0.0})

    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append((request.method, url))
        if "oauth2.googleapis.com/token" in url:
            return httpx.Response(200, json={"access_token": "acc-123", "expires_in": 3600})
        if url.startswith("https://www.googleapis.com/drive/v3/files?"):
            return httpx.Response(200, json={"id": "folder_abc", "name": "Batch_Test", "webViewLink": "https://drive.google.com/drive/folders/folder_abc"})
        if "/permissions" in url:
            return httpx.Response(200, json={"id": "anyoneWithLink"})
        if "upload/drive/v3/files" in url:
            # First upload call simulates transient 403 rateLimitExceeded, second succeeds
            upload_attempts = [c for c in calls if "upload/drive/v3/files" in c[1]]
            if len(upload_attempts) == 1:
                return httpx.Response(403, json={"error": {"reason": "rateLimitExceeded"}})
            return httpx.Response(200, json={"id": "file_xyz", "name": "sku1.jpg", "webViewLink": "https://drive.google.com/file/d/file_xyz/view"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    with patch("backend.drive_client.httpx.AsyncClient", side_effect=patched_client), patch(
        "backend.drive_client.asyncio.sleep", new=AsyncMock()
    ):
        folder = await drive_client.ensure_public_folder("Batch_Test")
        assert folder["folder_id"] == "folder_abc"

        uploaded = await drive_client.upload_image_bytes_to_drive(
            image_bytes=_make_jpeg_bytes((255, 255, 255), (1080, 1080)),
            filename="sku1.jpg",
            folder_id=folder["folder_id"],
        )
        assert uploaded["file_id"] == "file_xyz"
        assert uploaded["direct_url"] == "https://drive.google.com/uc?export=view&id=file_xyz"


def test_pandas_free_csv_parse_and_excel_export_roundtrip(tmp_path: Path):
    csv_bytes = (
        "id,sku,nama,status,kategori,brand,deskripsi,kandungan,cara_pakai,foto_1_sampul\n"
        "uuid-1,1002030060181,G2G ALL DAY GLOW SETTING SPRAY,aktif,Makeup,Glad2Glow,Desc asli,AHA BHA,Semprotkan,https://old.img/1.jpg\n"
    ).encode("utf-8")

    parsed = parse_catalog_workbook(csv_bytes, "g2g.csv")
    assert len(parsed["items"]) == 1
    item = parsed["items"][0]
    item["selected_cover_url"] = "https://drive.google.com/uc?export=view&id=file_xyz"
    item["selected_gallery_urls"] = []

    out_xlsx = tmp_path / "out.xlsx"
    export_catalog_to_excel(out_xlsx, parsed["items"])
    wb = load_workbook(out_xlsx)
    assert "Informasi Penjualan" in wb.sheetnames
    assert "Panduan Pengisian" in wb.sheetnames
    ws = wb["Informasi Penjualan"]
    headers = tuple(ws.cell(1, c).value for c in range(1, ws.max_column + 1))
    assert headers == SYSTEM_EXPORT_COLUMNS
    assert ws.cell(2, 2).value == "1002030060181"
    assert ws.cell(2, 7).value == "Desc asli"
    assert ws.cell(2, 8).value == "AHA BHA"
    assert ws.cell(2, 9).value == "Semprotkan"
    assert ws.cell(2, 10).value == "https://drive.google.com/uc?export=view&id=file_xyz"
