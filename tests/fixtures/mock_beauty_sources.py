"""Local mock servers simulating Sociolla, Watsons Indonesia, and BeautyHaul."""

from __future__ import annotations

import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from PIL import Image


def _png_bytes(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), rgb)
    img.save(buf, format="PNG")
    return buf.getvalue()


def _rgba_png_bytes(width: int, height: int, rgba: tuple[int, int, int, int]) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGBA", (width, height), rgba)
    img.save(buf, format="PNG")
    return buf.getvalue()


IMG_300 = _png_bytes(300, 300, (220, 220, 220))
IMG_1000 = _png_bytes(1000, 1000, (157, 43, 72))
IMG_1080 = _png_bytes(1080, 1080, (15, 118, 110))
IMG_800_TRANSPARENT = _rgba_png_bytes(800, 600, (29, 78, 216, 255))
IMG_OLD_250 = _png_bytes(250, 250, (140, 140, 140))


def _white_bg_packshot_png(size: int = 900) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (size, size), (255, 255, 255))
    # Draw centered product bottle rectangle
    for x in range(size // 3, (size * 2) // 3):
        for y in range(size // 4, (size * 3) // 4):
            img.putpixel((x, y), (157, 43, 72))
    img.save(buf, format="PNG")
    return buf.getvalue()


IMG_WHITE_900 = _white_bg_packshot_png(900)


class MockBeautySourcesHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path.endswith(".png") or path.endswith(".jpg"):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            if "low300" in path:
                self.wfile.write(IMG_300)
            elif "old250" in path:
                self.wfile.write(IMG_OLD_250)
            elif "white900" in path:
                self.wfile.write(IMG_WHITE_900)
            elif "hd1080" in path:
                self.wfile.write(IMG_1080)
            elif "rgba800" in path:
                self.wfile.write(IMG_800_TRANSPARENT)
            else:
                self.wfile.write(IMG_1000)
            return

        html = self._route(path, qs)
        if html is None:
            self.send_response(404)
            self.end_headers()
            return
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _route(self, path: str, qs: dict[str, list[str]]) -> str | None:
        q = (qs.get("q") or qs.get("text") or [""])[0].lower()

        # --- SOCIOLLA ---
        if path == "/sociolla/search":
            if "ovale" in q:
                # Ovale on Sociolla only has low-res 300px image -> triggers fallback in priority mode
                return """<!DOCTYPE html><html><body>
                <a class="product-card-link" href="/sociolla/p/ovale-lotion">Ovale Facial Lotion Bengkoang 200ml</a>
                </body></html>"""
            if "omg" in q:
                return """<!DOCTYPE html><html><body>
                <a class="product-card-link" href="/sociolla/p/omg-matte-kiss">OMG Matte Kiss Lip Cream 13 Latte</a>
                </body></html>"""
            return "<!DOCTYPE html><html><body><p>Tidak ditemukan</p></body></html>"

        if path == "/sociolla/p/ovale-lotion":
            return """<!DOCTYPE html><html><body>
            <h1 class="product-name">Ovale Facial Lotion Bengkoang 200ml</h1>
            <div class="product-gallery">
              <img src="/img/ovale_low300.png" alt="Ovale Low">
            </div>
            </body></html>"""

        if path == "/sociolla/p/omg-matte-kiss":
            return """<!DOCTYPE html><html><body>
            <h1 class="product-name">OMG Matte Kiss Lip Cream</h1>
            <div class="shade-list">
              <button type="button" class="shade-item" data-shade="13 Latte">13 Latte</button>
              <button type="button" class="shade-item" data-shade="01 Dreamy">01 Dreamy</button>
            </div>
            <div class="product-gallery">
              <img data-zoom-image="/img/omg_hd1080_cover.png" src="/img/omg_low300.png" alt="OMG Cover">
              <img data-src="/img/omg_rgba800_swatch.png" src="/img/placeholder.gif" alt="OMG Swatch">
            </div>
            </body></html>"""

        # --- WATSONS INDONESIA ---
        if path == "/watsons/search":
            if "ovale" in q:
                return """<!DOCTYPE html><html><body>
                <a class="productName" href="/watsons/p/ovale-bengkoang">Ovale Facial Lotion Bengkoang 200ml</a>
                </body></html>"""
            if "omg" in q:
                return """<!DOCTYPE html><html><body>
                <a class="productName" href="/watsons/p/omg-latte">OMG Matte Kiss 13 Latte</a>
                </body></html>"""
            return "<!DOCTYPE html><html><body><p>Empty</p></body></html>"

        if path == "/watsons/p/ovale-bengkoang":
            return """<!DOCTYPE html><html><body>
            <h1 class="product-name">Ovale Facial Lotion Bengkoang 200ml</h1>
            <div class="product-gallery">
              <img data-large_image="/img/ovale_hd1080_colored.png" src="/img/ovale_low300.png" alt="Ovale Lifestyle">
              <img srcset="/img/ovale_low300.png 300w, /img/ovale_hd900_white900.png 900w" src="/img/ovale_low300.png" alt="Ovale White BG Packshot">
            </div>
            </body></html>"""

        if path == "/watsons/p/omg-latte":
            return """<!DOCTYPE html><html><body>
            <h1 class="product-name">OMG Matte Kiss 13 Latte</h1>
            <div class="product-gallery">
              <img src="/img/watsons_omg_hd1000.png" alt="OMG Watsons">
            </div>
            </body></html>"""

        # --- BEAUTYHAUL ---
        if path == "/beautyhaul/search":
            if "ovale" in q or "omg" in q:
                return """<!DOCTYPE html><html><body>
                <a class="product-card-link" href="/beautyhaul/product/beauty-item">BeautyHaul Packshot Item</a>
                </body></html>"""
            return "<!DOCTYPE html><html><body><p>Empty</p></body></html>"

        if path == "/beautyhaul/product/beauty-item":
            return """<!DOCTYPE html><html><body>
            <h1 class="product-title">BeautyHaul Studio Packshot</h1>
            <div class="product-gallery">
              <img src="/img/bh_hd1080_studio.png" alt="BeautyHaul Studio">
            </div>
            </body></html>"""

        return None


class MockBeautySourcesServer:
    """Context manager running local mock endpoints for Sociolla, Watsons, and BeautyHaul."""

    def __init__(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), MockBeautySourcesHandler)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "MockBeautySourcesServer":
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.server.shutdown()
        self.server.server_close()
