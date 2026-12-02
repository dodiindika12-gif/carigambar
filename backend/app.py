"""FastAPI application for Beauty Catalog HD Cover Updater."""

from __future__ import annotations

import asyncio
import hmac
import io
import json
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from backend.auth import (
    clear_session_cookie,
    get_team_password,
    is_auth_required,
    is_request_authenticated,
    set_session_cookie,
)
from backend.catalog_io import (
    build_sample_catalog_items,
    parse_catalog_workbook,
    write_sample_catalog_excel,
)
from backend.config import (
    CatalogItemInput,
    CatalogJobConfig,
    ExtraWorkbookSheet,
    SourceConfig,
    get_presets,
    is_playwright_available,
    is_vercel_runtime,
    load_sources,
    reset_sources,
    save_sources,
)
from backend.drive_client import ensure_public_folder, get_drive_config_status, upload_image_bytes_to_drive
from backend.content_generator import (
    build_base_product_key,
    generate_product_copy,
    get_ai_provider_info,
    lookup_product_knowledge,
)
from backend.exporter import export_catalog_to_excel
from backend.fast_search import search_single_sku_fast, validate_public_http_url
from backend.image_tools import DEFAULT_USER_AGENT, build_images_zip, convert_to_square_1080, is_rembg_available
from backend.jobs import EXPORTS_DIR, catalog_job_manager
from backend.query_cleaner import clean_product_query

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
SAMPLE_XLSX_PATH = (
    Path("/tmp/sample_catalog_beautykendari.xlsx") if is_vercel_runtime() else (BASE_DIR / "sample_catalog.xlsx")
)

app = FastAPI(
    title="Beauty Catalog HD Cover Updater",
    version="3.0.0",
    description="Pencari & pengkurasi foto produk packshot HD multi-sumber untuk katalog beautykendari.id.",
)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


PUBLIC_API_PATHS = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout"}


@app.middleware("http")
async def team_auth_middleware(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.url.path not in PUBLIC_API_PATHS:
        if not is_request_authenticated(request):
            return JSONResponse(status_code=401, content={"detail": "Autentikasi tim diperlukan."})
    return await call_next(request)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"detail": f"Kesalahan server ({type(exc).__name__}): {exc}"},
    )


class CleanQueryBatchRequest(BaseModel):
    items: list[dict[str, str]]


class SourcesUpdateRequest(BaseModel):
    sources: list[SourceConfig]


class ItemSelectionUpdateRequest(BaseModel):
    selected_cover_url: str | None = None
    selected_gallery_urls: list[str] | None = None
    selected_source_name: str | None = None
    search_query: str | None = None


class RescrapeItemRequest(BaseModel):
    search_query: str = Field(min_length=1)
    search_mode: str | None = None


class CatalogExportRequest(BaseModel):
    items: list[dict[str, Any]]
    search_mode: str = "priority_fallback"
    sheet_name: str = "Informasi Penjualan"
    extra_sheets: list[ExtraWorkbookSheet] = Field(default_factory=list)


class ZipExportRequest(BaseModel):
    items: list[dict[str, Any]]
    convert_square: bool = True
    image_format: str = "JPG"
    auto_remove_bg: bool = False


class AuthLoginRequest(BaseModel):
    password: str = Field(min_length=1)


class SingleSkuSearchRequest(BaseModel):
    item: CatalogItemInput
    source_ids: list[str] = Field(default_factory=list)
    min_hd_px: int = Field(default=500, ge=100, le=2000)
    shopify_domain: str = ""
    search_mode: str = "priority_fallback"


class DriveInitFolderRequest(BaseModel):
    folder_name: str = Field(min_length=1, max_length=120)
    parent_folder_id: str = ""


class GenerateContentRequest(BaseModel):
    item: dict[str, Any]
    shopify_domain: str = ""
    fill_only_empty: bool = True
    use_ai: bool = True


@app.get("/", response_class=HTMLResponse)
async def serve_index() -> HTMLResponse:
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend tidak ditemukan.")
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


@app.get("/konten", response_class=HTMLResponse)
async def serve_konten() -> HTMLResponse:
    konten_path = FRONTEND_DIR / "konten.html"
    if not konten_path.exists():
        raise HTTPException(status_code=404, detail="Halaman konten tidak ditemukan.")
    return HTMLResponse(konten_path.read_text(encoding="utf-8"))


@app.get("/api/health")
async def healthcheck() -> dict[str, Any]:
    pw_ok = is_playwright_available()
    vercel_env = is_vercel_runtime()
    return {
        "status": "ok",
        "service": "Beauty Catalog HD Cover Updater",
        "rembg_available": is_rembg_available(),
        "playwright_available": pw_ok,
        "vercel_runtime": vercel_env,
        "serverless_mode": vercel_env or not pw_ok,
        "drive_status": get_drive_config_status(),
        "auth_required": is_auth_required(),
        "ai": get_ai_provider_info(),
        "serper_configured": bool((os.environ.get("SERPER_API_KEY") or "").strip()),
        "google_cse_configured": bool(
            (os.environ.get("GOOGLE_CSE_API_KEY") or "").strip()
            and (os.environ.get("GOOGLE_CSE_CX") or "").strip()
        ),
    }


@app.get("/api/auth/status")
async def auth_status(request: Request) -> dict[str, Any]:
    return {
        "auth_required": is_auth_required(),
        "authenticated": is_request_authenticated(request),
    }


@app.post("/api/auth/login")
async def auth_login(req: AuthLoginRequest, request: Request) -> JSONResponse:
    expected = get_team_password()
    if expected and not hmac.compare_digest(req.password.strip(), expected):
        raise HTTPException(status_code=401, detail="Password akses tim salah.")
    resp = JSONResponse({"ok": True, "authenticated": True})
    set_session_cookie(resp, request)
    return resp


@app.post("/api/auth/logout")
async def auth_logout() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    clear_session_cookie(resp)
    return resp


@app.get("/api/presets")
async def list_presets() -> dict[str, Any]:
    return {"presets": [p.model_dump() for p in get_presets()]}


# --- Source Management Endpoints ---
@app.get("/api/sources")
async def get_sources() -> dict[str, Any]:
    return {"sources": [s.model_dump() for s in load_sources()]}


@app.put("/api/sources")
async def update_sources(req: SourcesUpdateRequest) -> dict[str, Any]:
    if not req.sources:
        raise HTTPException(status_code=400, detail="Minimal harus ada 1 sumber website.")
    saved = save_sources(req.sources)
    return {"sources": [s.model_dump() for s in saved]}


@app.post("/api/sources/reset")
async def restore_default_sources() -> dict[str, Any]:
    saved = reset_sources()
    return {"sources": [s.model_dump() for s in saved]}


# --- Catalog Import & Smart Query Cleaner Endpoints ---
@app.post("/api/catalog/upload")
async def upload_catalog(file: UploadFile = File(...)) -> dict[str, Any]:
    raw_bytes = await file.read()
    try:
        parsed = parse_catalog_workbook(raw_bytes, file.filename or "catalog.xlsx")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"File tidak dapat dibaca ({type(exc).__name__}): {exc}") from exc
    return {
        "items": parsed["items"],
        "filename": file.filename,
        "sheet_name": parsed["sheet_name"],
        "extra_sheets": parsed["extra_sheets"],
    }


@app.get("/api/catalog/sample")
async def get_sample_catalog() -> dict[str, Any]:
    return {
        "items": build_sample_catalog_items(),
        "filename": "sample_catalog.xlsx",
        "sheet_name": "Informasi Penjualan",
        "extra_sheets": [],
    }


@app.get("/api/catalog/template")
async def download_sample_template() -> FileResponse:
    write_sample_catalog_excel(SAMPLE_XLSX_PATH)
    return FileResponse(
        path=str(SAMPLE_XLSX_PATH),
        filename="sample_catalog_beautykendari.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.post("/api/query/clean")
async def clean_queries(req: CleanQueryBatchRequest) -> dict[str, Any]:
    results = []
    for row in req.items:
        res = clean_product_query(
            brand=row.get("brand", ""),
            product_name=row.get("product_name", ""),
            variant=row.get("variant", ""),
        )
        results.append(
            {
                "query": res.query,
                "brand": res.brand,
                "core_name": res.core_name,
                "variant_part": res.variant_part,
            }
        )
    return {"results": results}


# --- Catalog Multi-Source Job Endpoints ---
@app.post("/api/catalog-jobs")
async def create_catalog_job(config: CatalogJobConfig) -> dict[str, Any]:
    if not is_playwright_available():
        raise HTTPException(
            status_code=400,
            detail="Playwright tidak tersedia di lingkungan serverless. Gunakan endpoint /api/sku/search (Mode Cloud Cepat).",
        )
    job = await catalog_job_manager.start_job(config)
    return job.to_dict(include_items=False, include_logs=True)


@app.get("/api/catalog-jobs/{job_id}")
async def get_catalog_job(job_id: str) -> dict[str, Any]:
    job = catalog_job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    return job.to_dict(include_items=True, include_logs=True)


@app.post("/api/catalog-jobs/{job_id}/pause")
async def pause_catalog_job(job_id: str) -> dict[str, Any]:
    job = await catalog_job_manager.pause_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    return job.to_dict(include_items=False, include_logs=False)


@app.post("/api/catalog-jobs/{job_id}/resume")
async def resume_catalog_job(job_id: str) -> dict[str, Any]:
    job = await catalog_job_manager.resume_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    return job.to_dict(include_items=False, include_logs=False)


@app.post("/api/catalog-jobs/{job_id}/cancel")
async def cancel_catalog_job(job_id: str) -> dict[str, Any]:
    job = await catalog_job_manager.cancel_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    return job.to_dict(include_items=False, include_logs=False)


@app.patch("/api/catalog-jobs/{job_id}/items/{item_id}")
async def patch_catalog_item_selection(
    job_id: str,
    item_id: str,
    req: ItemSelectionUpdateRequest,
) -> dict[str, Any]:
    updated = catalog_job_manager.update_item_selection(
        job_id=job_id,
        item_id=item_id,
        selected_cover_url=req.selected_cover_url,
        selected_gallery_urls=req.selected_gallery_urls,
        selected_source_name=req.selected_source_name,
        search_query=req.search_query,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Item atau job tidak ditemukan.")
    return {"item": updated}


@app.post("/api/catalog-jobs/{job_id}/items/{item_id}/rescrape")
async def rescrape_single_catalog_item(
    job_id: str,
    item_id: str,
    req: RescrapeItemRequest,
) -> dict[str, Any]:
    updated = await catalog_job_manager.rescrape_item(
        job_id=job_id,
        item_id=item_id,
        new_query=req.search_query,
        search_mode=req.search_mode,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Item atau job tidak ditemukan.")
    return {"item": updated}


@app.get("/api/catalog-jobs/{job_id}/events")
async def stream_catalog_job_events(job_id: str) -> StreamingResponse:
    job = catalog_job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    queue = catalog_job_manager.subscribe(job_id)
    if queue is None:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")

    def _fmt(event_name: str, payload: Any) -> str:
        return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"

    async def event_generator():
        try:
            yield _fmt("snapshot", job.to_dict(include_items=True, include_logs=True))
            if job.status in ("completed", "cancelled", "failed"):
                yield _fmt("done", job.to_dict(include_items=True, include_logs=False))
                return
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield _fmt(event["type"], event["data"])
                    if event["type"] == "done":
                        break
                except asyncio.TimeoutError:
                    yield _fmt("ping", {})
        finally:
            catalog_job_manager.unsubscribe(job_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/catalog-jobs/{job_id}/download")
async def download_catalog_job_excel(job_id: str) -> FileResponse:
    job = catalog_job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    out_path = catalog_job_manager._refresh_excel(job)
    return FileResponse(
        path=str(out_path),
        filename=out_path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# --- Direct Export (Excel & Bulk ZIP with 1:1 1080x1080 Converter) ---
@app.post("/api/export-catalog")
async def export_catalog_excel_direct(req: CatalogExportRequest) -> FileResponse:
    out_path = catalog_job_manager.exports_dir / "beauty_catalog_hd_covers.xlsx"
    export_catalog_to_excel(
        output_path=out_path,
        items=req.items,
        metadata={"search_mode": req.search_mode, "status": "exported"},
        logs=[{"timestamp": "-", "level": "INFO", "message": f"Ekspor kurasi visual {len(req.items)} produk."}],
        sheet_name=req.sheet_name,
        extra_sheets=[s.model_dump() for s in req.extra_sheets],
    )
    return FileResponse(
        path=str(out_path),
        filename="informasi_penjualan_updated.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.post("/api/export-zip")
async def export_selected_images_zip(req: ZipExportRequest) -> FileResponse:
    out_zip = catalog_job_manager.exports_dir / "beauty_catalog_hd_images.zip"
    try:
        _, manifest = await build_images_zip(
            items=req.items,
            output_zip_path=out_zip,
            convert_square=req.convert_square,
            image_format=req.image_format,
            auto_remove_bg=req.auto_remove_bg,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not manifest:
        raise HTTPException(status_code=400, detail="Tidak ada gambar terpilih untuk diunduh ke ZIP.")
    suffix = "1080x1080" if req.convert_square else "original"
    return FileResponse(
        path=str(out_zip),
        filename=f"beautykendari_hd_covers_{suffix}.zip",
        media_type="application/zip",
    )


# --- Stateless Vercel Endpoints (Per-SKU Fast Search, Image Proxy & Google Drive Upload) ---
@app.post("/api/sku/search")
async def search_single_sku_endpoint(req: SingleSkuSearchRequest) -> dict[str, Any]:
    result = await search_single_sku_fast(
        item_in=req.item,
        source_ids=req.source_ids,
        min_hd_px=req.min_hd_px,
        shopify_domain=req.shopify_domain,
        search_mode=req.search_mode,
    )
    return {"item": result}


@app.get("/api/image-proxy")
async def proxy_remote_image(url: str = Query(..., min_length=8)) -> Response:
    try:
        validated = validate_public_http_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=18.0) as client:
            resp = await client.get(validated, headers={"User-Agent": DEFAULT_USER_AGENT})
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal mengunduh gambar sumber: {exc}") from exc

    if resp.status_code != 200 or not resp.content:
        raise HTTPException(status_code=502, detail=f"Sumber gambar mengembalikan HTTP {resp.status_code}.")
    if len(resp.content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Ukuran gambar melebihi batas 15 MB.")

    content_type = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip().lower()
    if not content_type.startswith("image/"):
        try:
            with Image.open(io.BytesIO(resp.content)) as im:
                fmt = (im.format or "JPEG").lower()
                content_type = f"image/{fmt}"
        except Exception as exc:
            raise HTTPException(status_code=415, detail="URL bukan file gambar yang valid.") from exc

    return Response(
        content=resp.content,
        media_type=content_type,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "public, max-age=3600",
        },
    )


@app.get("/api/drive/status")
async def drive_config_status() -> dict[str, Any]:
    return get_drive_config_status()


@app.post("/api/drive/init-folder")
async def drive_init_folder(req: DriveInitFolderRequest) -> dict[str, str]:
    try:
        return await ensure_public_folder(
            folder_name=req.folder_name,
            parent_folder_id=req.parent_folder_id,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/drive/upload-image")
async def drive_upload_image(
    file: UploadFile | None = File(default=None),
    image_url: str = Form(default=""),
    filename: str = Form(...),
    folder_id: str = Form(default=""),
    convert_square: bool = Form(default=True),
) -> dict[str, str]:
    raw_bytes: bytes = b""
    if file is not None:
        raw_bytes = await file.read()
    elif image_url.strip():
        try:
            validated = validate_public_http_url(image_url.strip())
            async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
                resp = await client.get(validated, headers={"User-Agent": DEFAULT_USER_AGENT})
            if resp.status_code != 200 or not resp.content:
                raise HTTPException(status_code=502, detail=f"Gagal ambil gambar URL (HTTP {resp.status_code}).")
            raw_bytes = resp.content
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Gagal mengunduh gambar dari URL: {exc}") from exc
    else:
        raise HTTPException(status_code=400, detail="Wajib menyertakan file gambar atau image_url.")

    if not raw_bytes:
        raise HTTPException(status_code=400, detail="File gambar kosong.")

    final_bytes = raw_bytes
    if convert_square:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as im:
                already_square_jpg = im.size == (1080, 1080) and (im.format or "").upper() == "JPEG"
            if not already_square_jpg:
                final_bytes, _ = convert_to_square_1080(
                    raw_bytes,
                    output_format="JPG",
                    auto_remove_bg=is_rembg_available() and file is None,
                )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Gagal memproses gambar ke 1:1 JPG: {exc}") from exc

    safe_name = Path(filename).name
    if not safe_name.lower().endswith(".jpg"):
        safe_name = f"{Path(safe_name).stem}.jpg"

    try:
        return await upload_image_bytes_to_drive(
            image_bytes=final_bytes,
            filename=safe_name,
            folder_id=folder_id,
            mime_type="image/jpeg",
            share_file_anyone=True,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# --- Menu 2: Deskripsi, Kandungan & Cara Pakai Generator Endpoint ---
@app.post("/api/content/generate")
async def generate_sku_content_endpoint(req: GenerateContentRequest) -> dict[str, Any]:
    item = dict(req.item)
    brand = str(item.get("raw_brand") or item.get("brand") or "").strip()
    nama = str(item.get("product_name") or item.get("nama") or "").strip()
    kategori = str(item.get("kategori") or "").strip()
    if not nama:
        raise HTTPException(status_code=400, detail="Nama produk tidak boleh kosong.")

    base_key = build_base_product_key(brand, nama)
    cur_desc = str(item.get("deskripsi") or "").strip()
    cur_kand = str(item.get("kandungan") or "").strip()
    cur_cara = str(item.get("cara_pakai") or "").strip()

    if req.fill_only_empty and cur_desc and cur_kand and cur_cara:
        item["content_status"] = "preserved"
        item["content_source_info"] = "Dipertahankan (sudah terisi)"
        return {"item": item, "base_key": base_key, "ai_used": False, "sources_used": []}

    evidence = await lookup_product_knowledge(
        brand=brand,
        nama=nama,
        shopify_domain=req.shopify_domain,
        kategori=kategori,
    )
    generated = await generate_product_copy(
        brand=brand,
        nama=nama,
        kategori=kategori,
        evidence=evidence,
        use_ai=req.use_ai,
    )

    if not req.fill_only_empty or not cur_desc:
        item["deskripsi"] = generated["deskripsi"]
    if not req.fill_only_empty or not cur_kand:
        item["kandungan"] = generated["kandungan"]
    if not req.fill_only_empty or not cur_cara:
        item["cara_pakai"] = generated["cara_pakai"]

    src_list = generated.get("sources_used") or []
    src_label = ", ".join(src_list) if src_list else "Ekstraktor Katalog ID"
    ai_prefix = "AI + " if generated.get("ai_used") else ""
    item["content_source_info"] = f"{ai_prefix}{src_label}"
    item["content_status"] = "done"

    return {
        "item": item,
        "base_key": base_key,
        "ai_used": bool(generated.get("ai_used")),
        "sources_used": src_list,
    }
