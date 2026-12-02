"""Image inspection, white-BG detection, rembg cutout, 1:1 1080x1080 conversion, and ZIP bundling."""

from __future__ import annotations

import asyncio
import colorsys
import csv
import io
import os
import re
import threading
import zipfile
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageFile

ImageFile.LOAD_TRUNCATED_IMAGES = True

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _slugify_filename(text: str, max_len: int = 56) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (text or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_.")
    return (cleaned or "produk")[:max_len]


def _flatten_to_white_rgb(img: Image.Image) -> Image.Image:
    """Convert any Pillow image mode to RGB, compositing transparency onto pure white."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.split()[3])
        return canvas
    return img.convert("RGB")


def compute_corner_rgb_average(img: Image.Image) -> tuple[float, float, float]:
    """Compute average (R, G, B) across the 4 corner regions of an image."""
    rgb = _flatten_to_white_rgb(img)
    w, h = rgb.size
    if w <= 0 or h <= 0:
        return (0.0, 0.0, 0.0)

    patch = max(1, min(12, int(min(w, h) * 0.04)))
    corners = [
        (0, 0, patch, patch),
        (max(0, w - patch), 0, w, patch),
        (0, max(0, h - patch), patch, h),
        (max(0, w - patch), max(0, h - patch), w, h),
    ]

    total_r = 0.0
    total_g = 0.0
    total_b = 0.0
    total_pixels = 0
    for box in corners:
        region = rgb.crop(box)
        pixels = list(region.getdata())
        if not pixels:
            continue
        for r, g, b in pixels:
            total_r += r
            total_g += g
            total_b += b
        total_pixels += len(pixels)

    if total_pixels == 0:
        return (0.0, 0.0, 0.0)
    return (total_r / total_pixels, total_g / total_pixels, total_b / total_pixels)


def is_white_background(raw_bytes: bytes, threshold: int = 240) -> bool:
    """Return True if the 4-corner average RGB of the image meets threshold (RGB >= 240)."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            avg_r, avg_g, avg_b = compute_corner_rgb_average(img)
            return avg_r >= threshold and avg_g >= threshold and avg_b >= threshold
    except Exception:
        return False


def is_flat_icon_graphic(img: Image.Image) -> bool:
    """
    Detect flat 1-2 hue line-art / UI icons (e.g. category icons on white background).

    Applies only to images with max dimension <= 550px so genuine HD product packshots
    are never discarded.
    """
    w, h = img.size
    if w <= 0 or h <= 0 or max(w, h) > 550:
        return False

    rgb = _flatten_to_white_rgb(img).resize((64, 64), Image.Resampling.NEAREST)
    pixels = list(rgb.getdata())
    if not pixels:
        return False

    buckets = {(r // 24, g // 24, b // 24) for r, g, b in pixels}
    if len(buckets) <= 4:
        return True
    if len(buckets) > 24:
        return False

    white_count = 0
    hue_bins: set[int] = set()
    for r, g, b in pixels:
        if r >= 235 and g >= 235 and b >= 235:
            white_count += 1
            continue
        hue, sat, _ = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        if sat > 0.25:
            hue_bins.add(int(hue * 24) % 24)

    white_ratio = white_count / len(pixels)
    return white_ratio >= 0.45 and len(hue_bins) <= 2


def inspect_image_info(raw_bytes: bytes, white_threshold: int = 240) -> dict[str, Any] | None:
    """Read (width, height), white-background status, and flat-icon heuristic from image bytes."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            w, h = img.size
            if w <= 0 or h <= 0:
                return None
            avg_r, avg_g, avg_b = compute_corner_rgb_average(img)
            return {
                "width": int(w),
                "height": int(h),
                "is_white_bg": bool(
                    avg_r >= white_threshold and avg_g >= white_threshold and avg_b >= white_threshold
                ),
                "is_flat_icon": is_flat_icon_graphic(img),
                "corner_avg_rgb": (round(avg_r, 1), round(avg_g, 1), round(avg_b, 1)),
            }
    except Exception:
        return None


def inspect_image_bytes_dimensions(raw_bytes: bytes) -> tuple[int, int] | None:
    """Read pixel dimensions (width, height) from raw image bytes using Pillow."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            w, h = img.size
            if w > 0 and h > 0:
                return int(w), int(h)
    except Exception:
        return None
    return None


async def probe_remote_image_info(
    url: str,
    client: httpx.AsyncClient | None = None,
    timeout_s: float = 8.0,
    white_threshold: int = 240,
    max_bytes: int = 4 * 1024 * 1024,
) -> dict[str, Any] | None:
    """Fetch remote image bytes (up to max_bytes) to determine dimensions and white-BG status."""
    if not url or not url.startswith(("http://", "https://")):
        return None

    async def _fetch(c: httpx.AsyncClient) -> dict[str, Any] | None:
        try:
            async with c.stream("GET", url, timeout=timeout_s, follow_redirects=True) as resp:
                if resp.status_code >= 400:
                    return None
                buf = bytearray()
                parser = ImageFile.Parser()
                header_dims: tuple[int, int] | None = None
                exceeded = False

                async for chunk in resp.aiter_bytes(chunk_size=32768):
                    if not chunk:
                        continue
                    if len(buf) + len(chunk) > max_bytes:
                        exceeded = True
                        break
                    buf.extend(chunk)
                    if header_dims is None:
                        parser.feed(chunk)
                        if parser.image and parser.image.size[0] > 0 and parser.image.size[1] > 0:
                            header_dims = (int(parser.image.size[0]), int(parser.image.size[1]))

                if not exceeded and buf:
                    full_info = inspect_image_info(bytes(buf), white_threshold=white_threshold)
                    if full_info:
                        return full_info

                if header_dims:
                    return {
                        "width": header_dims[0],
                        "height": header_dims[1],
                        "is_white_bg": False,
                    }
        except Exception:
            return None
        return None

    if client is not None:
        return await _fetch(client)

    async with httpx.AsyncClient(headers={"User-Agent": DEFAULT_USER_AGENT}) as own_client:
        return await _fetch(own_client)


async def probe_remote_image_dimensions(
    url: str,
    client: httpx.AsyncClient | None = None,
    timeout_s: float = 8.0,
) -> tuple[int, int] | None:
    """Convenience wrapper returning only (width, height) for a remote image URL."""
    info = await probe_remote_image_info(url, client=client, timeout_s=timeout_s)
    if info:
        return info["width"], info["height"]
    return None


_REMBG_SESSION: Any = None
_REMBG_LOCK = threading.Lock()


def is_rembg_available() -> bool:
    """Return True if the optional rembg package is installed and importable."""
    try:
        import rembg  # noqa: F401

        return True
    except ImportError:
        return False


def _get_rembg_session() -> Any:
    """Lazily initialize and cache a lightweight rembg session (silueta by default)."""
    global _REMBG_SESSION
    if _REMBG_SESSION is not None:
        return _REMBG_SESSION
    import rembg

    new_session = getattr(rembg, "new_session", None)
    if new_session is None:
        return None
    with _REMBG_LOCK:
        if _REMBG_SESSION is None:
            model_name = os.environ.get("REMBG_MODEL", "silueta").strip() or "silueta"
            _REMBG_SESSION = new_session(model_name)
    return _REMBG_SESSION


def remove_background_to_white(raw_bytes: bytes, white_threshold: int = 240) -> bytes:
    """
    Remove non-white background using rembg and composite onto a pure white (#FFFFFF) canvas.

    Skips rembg processing if the image already passes 4-corner white-background detection.
    """
    if is_white_background(raw_bytes, threshold=white_threshold):
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = _flatten_to_white_rgb(img)
            out = io.BytesIO()
            rgb.save(out, format="PNG")
            return out.getvalue()

    try:
        from rembg import remove as rembg_remove
    except ImportError as exc:
        raise RuntimeError(
            "Fitur Auto-Remove BG membutuhkan library 'rembg' dan 'onnxruntime'. "
            "Pasang dengan: pip install rembg onnxruntime"
        ) from exc

    session = _get_rembg_session()
    cutout_bytes = rembg_remove(raw_bytes, session=session) if session is not None else rembg_remove(raw_bytes)
    with Image.open(io.BytesIO(cutout_bytes)) as fg:
        white_rgb = _flatten_to_white_rgb(fg)
        out = io.BytesIO()
        white_rgb.save(out, format="PNG")
        return out.getvalue()


def convert_to_square_1080(
    raw_bytes: bytes,
    output_format: str = "JPG",
    target_size: int = 1080,
    padding_ratio: float = 0.90,
) -> bytes:
    """Convert an image into a clean 1:1 1080x1080 white-background JPG or WebP."""
    fmt = "WEBP" if output_format.strip().upper() == "WEBP" else "JPEG"
    with Image.open(io.BytesIO(raw_bytes)) as src:
        try:
            from PIL import ImageOps

            src = ImageOps.exif_transpose(src)
        except Exception:
            pass

        working = _flatten_to_white_rgb(src)
        max_inner = max(100, int(target_size * padding_ratio))
        w, h = working.size
        if w <= 0 or h <= 0:
            raise ValueError("Dimensi gambar tidak valid.")

        scale = min(max_inner / w, max_inner / h)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        resized = working.resize((new_w, new_h), Image.Resampling.LANCZOS)

        canvas = Image.new("RGB", (target_size, target_size), (255, 255, 255))
        offset_x = (target_size - new_w) // 2
        offset_y = (target_size - new_h) // 2
        canvas.paste(resized, (offset_x, offset_y))

        out_buf = io.BytesIO()
        if fmt == "WEBP":
            canvas.save(out_buf, format="WEBP", quality=90, method=4)
        else:
            canvas.save(out_buf, format="JPEG", quality=92, optimize=True)
        return out_buf.getvalue()


def _detect_raw_extension(raw_bytes: bytes, url: str) -> str:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            if fmt == "PNG":
                return "png"
            if fmt == "WEBP":
                return "webp"
            if fmt in ("JPEG", "JPG"):
                return "jpg"
    except Exception:
        pass
    low = url.lower().split("?")[0]
    for ext in ("png", "webp", "jpeg", "jpg"):
        if low.endswith(f".{ext}"):
            return "jpg" if ext == "jpeg" else ext
    return "jpg"


async def build_images_zip(
    items: list[dict[str, Any]],
    output_zip_path: str | Path,
    convert_square: bool = True,
    image_format: str = "JPG",
    auto_remove_bg: bool = False,
    concurrency: int = 4,
) -> tuple[Path, list[dict[str, str]]]:
    """
    Download selected cover & gallery images and bundle into a ZIP.

    When auto_remove_bg=True, removes non-white backgrounds via rembg onto white before saving/squaring.
    """
    dest = Path(output_zip_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    target_fmt = "WEBP" if image_format.strip().upper() == "WEBP" else "JPG"
    target_ext = "webp" if target_fmt == "WEBP" else "jpg"

    if auto_remove_bg and not is_rembg_available():
        raise RuntimeError(
            "Opsi 'Auto-Remove BG to White' membutuhkan library 'rembg'. "
            "Pasang di environment Anda dengan: pip install rembg onnxruntime"
        )

    tasks_meta: list[dict[str, Any]] = []
    for item in items:
        sku = _slugify_filename(str(item.get("sku", "SKU")), max_len=24)
        name_slug = _slugify_filename(
            str(item.get("search_query") or item.get("product_name") or "produk"),
            max_len=40,
        )
        urls: list[str] = []
        cover = str(item.get("selected_cover_url") or "").strip()
        if cover:
            urls.append(cover)
        for g_url in item.get("selected_gallery_urls") or []:
            u = str(g_url or "").strip()
            if u and u not in urls:
                urls.append(u)

        for idx, url in enumerate(urls, start=1):
            is_cover_slot = bool(cover) and idx == 1
            suffix = "cover" if is_cover_slot else f"galeri_{idx}"
            tasks_meta.append(
                {
                    "sku": str(item.get("sku", "")),
                    "product_name": str(item.get("product_name", "")),
                    "base_filename": f"{sku}_{name_slug}_{idx:02d}_{suffix}",
                    "url": url,
                    "role": "Sampul Utama" if is_cover_slot else f"Galeri {idx}",
                }
            )

    sem = asyncio.Semaphore(max(1, min(concurrency, 8)))

    async with httpx.AsyncClient(headers={"User-Agent": DEFAULT_USER_AGENT}, follow_redirects=True) as client:

        async def _download_one(meta: dict[str, Any]) -> tuple[dict[str, Any], bytes | None, str | None]:
            async with sem:
                try:
                    resp = await client.get(meta["url"], timeout=15.0)
                    resp.raise_for_status()
                    raw = resp.content
                    if auto_remove_bg:
                        raw = await asyncio.to_thread(remove_background_to_white, raw)
                    if convert_square:
                        processed = convert_to_square_1080(raw, output_format=target_fmt)
                        return meta, processed, target_ext
                    if auto_remove_bg:
                        # Save cleanly in requested target format with white background
                        with Image.open(io.BytesIO(raw)) as img:
                            out_buf = io.BytesIO()
                            if target_fmt == "WEBP":
                                img.convert("RGB").save(out_buf, format="WEBP", quality=90)
                            else:
                                img.convert("RGB").save(out_buf, format="JPEG", quality=92, optimize=True)
                            return meta, out_buf.getvalue(), target_ext
                    ext = _detect_raw_extension(raw, meta["url"])
                    return meta, raw, ext
                except Exception as exc:
                    return meta, None, str(exc)

        results = await asyncio.gather(*[_download_one(m) for m in tasks_meta])

    manifest_rows: list[dict[str, str]] = []
    used_names: set[str] = set()

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for meta, payload_bytes, ext_or_err in results:
            if payload_bytes is not None and ext_or_err:
                filename = f"{meta['base_filename']}.{ext_or_err}"
                counter = 2
                while filename in used_names:
                    filename = f"{meta['base_filename']}_{counter}.{ext_or_err}"
                    counter += 1
                used_names.add(filename)
                zf.writestr(filename, payload_bytes)
                manifest_rows.append(
                    {
                        "SKU": meta["sku"],
                        "Nama Produk": meta["product_name"],
                        "Peran": meta["role"],
                        "File ZIP": filename,
                        "URL Sumber": meta["url"],
                        "Status": "OK",
                    }
                )
            else:
                manifest_rows.append(
                    {
                        "SKU": meta["sku"],
                        "Nama Produk": meta["product_name"],
                        "Peran": meta["role"],
                        "File ZIP": "",
                        "URL Sumber": meta["url"],
                        "Status": f"GAGAL: {ext_or_err}",
                    }
                )

        csv_buf = io.StringIO()
        writer = csv.DictWriter(
            csv_buf,
            fieldnames=["SKU", "Nama Produk", "Peran", "File ZIP", "URL Sumber", "Status"],
        )
        writer.writeheader()
        writer.writerows(manifest_rows)
        zf.writestr("manifest.csv", csv_buf.getvalue().encode("utf-8"))

    return dest, manifest_rows
