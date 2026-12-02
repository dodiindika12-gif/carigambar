"""Local mock e-commerce HTTP server for deterministic Playwright end-to-end tests."""

from __future__ import annotations

import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


def _make_png(width: int, height: int, rgb: tuple[int, int, int] = (184, 50, 84)) -> bytes:
    """Generate a valid solid-color PNG of arbitrary dimensions using stdlib zlib."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(rgb) * width
    raw = row * height
    idat = zlib.compress(raw, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


PNG_PRODUCT = _make_png(120, 120, (184, 50, 84))
PNG_ICON = _make_png(24, 24, (90, 90, 90))


class MockStoreHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return  # suppress stderr logs during pytest

    def do_GET(self) -> None:
        clean_path = urlparse(self.path).path
        if clean_path.endswith((".jpg", ".png", ".svg")):
            self.send_response(200)
            ctype = "image/svg+xml" if clean_path.endswith(".svg") else "image/png"
            self.send_header("Content-Type", ctype)
            self.end_headers()
            if ctype == "image/svg+xml":
                self.wfile.write(b"<svg xmlns='http://www.w3.org/2000/svg' width='24' height='24'></svg>")
            elif "icon" in clean_path or "logo" in clean_path:
                self.wfile.write(PNG_ICON)
            else:
                self.wfile.write(PNG_PRODUCT)
            return

        html = self._render_route(self.path)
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

    def _render_route(self, path: str) -> str | None:
        if path in ("/", "/category", "/category?page=1"):
            return """<!DOCTYPE html>
<html lang="id">
<head><title>Katalog Produk Kecantikan</title></head>
<body>
  <header><img src="/assets/brand-logo.png" width="24" height="24" alt="logo"></header>
  <main>
    <h1>Katalog Lip Cream</h1>
    <div class="product-card">
      <a class="product-card-link" href="/p/velvet-lip-matte">Velvet Lip Matte</a>
    </div>
    <div class="product-card">
      <a class="product-card-link" href="/p/hydrating-serum">Hydrating Serum</a>
    </div>
    <nav class="pagination">
      <a rel="next" href="/category?page=2">Halaman Berikutnya</a>
    </nav>
  </main>
</body>
</html>"""
        if path == "/category?page=2":
            return """<!DOCTYPE html>
<html lang="id">
<head><title>Katalog Halaman 2</title></head>
<body>
  <main>
    <div class="product-card">
      <a class="product-card-link" href="/p/sunscreen-gel">Sunscreen Gel SPF50</a>
    </div>
  </main>
</body>
</html>"""
        if path == "/p/velvet-lip-matte":
            return """<!DOCTYPE html>
<html lang="id">
<head><title>Velvet Lip Matte | MockStore</title></head>
<body>
  <header>
    <img src="/static/logo-header.png" width="32" height="32" alt="Site Logo">
  </header>
  <main>
    <h1 class="product-name">Velvet Lip Matte</h1>
    <div class="shade-list">
      <button type="button" class="shade-item" data-shade="01 Roseberry">01 Roseberry</button>
      <button type="button" class="shade-item" data-shade="02 Terracotta">02 Terracotta</button>
    </div>
    <div class="product-gallery" id="gallery">
      <img src="/img/roseberry-front.jpg?w=300" srcset="/img/roseberry-front.jpg?w=300 300w, /img/roseberry-front.jpg?w=1200 1200w" alt="Roseberry Front">
      <img data-src="/img/roseberry-swatch-full.jpg" src="/img/placeholder.gif" alt="Roseberry Swatch">
      <img src="/img/icon-halal.png" width="24" height="24" alt="icon">
    </div>
  </main>
  <script>
    const map = {
      "01 Roseberry": [
        { src: "/img/roseberry-front.jpg?w=300", srcset: "/img/roseberry-front.jpg?w=300 300w, /img/roseberry-front.jpg?w=1200 1200w" },
        { dataSrc: "/img/roseberry-swatch-full.jpg", src: "/img/roseberry-swatch-full.jpg" }
      ],
      "02 Terracotta": [
        { src: "/img/terracotta-front.jpg?w=1200", srcset: "/img/terracotta-front.jpg?w=400 400w, /img/terracotta-front.jpg?w=1200 1200w" },
        { dataSrc: "/img/terracotta-arm.jpg", src: "/img/terracotta-arm.jpg" },
        { dataSrc: "/img/terracotta-pack.jpg", src: "/img/terracotta-pack.jpg" }
      ]
    };
    document.querySelectorAll('.shade-item').forEach(btn => {
      btn.addEventListener('click', () => {
        const shade = btn.getAttribute('data-shade');
        const gallery = document.getElementById('gallery');
        gallery.innerHTML = '';
        for (const item of map[shade]) {
          const img = document.createElement('img');
          if (item.srcset) img.setAttribute('srcset', item.srcset);
          if (item.dataSrc) img.setAttribute('data-src', item.dataSrc);
          img.setAttribute('src', item.src);
          gallery.appendChild(img);
        }
      });
    });
  </script>
</body>
</html>"""
        if path == "/p/hydrating-serum":
            return """<!DOCTYPE html>
<html lang="id">
<head><title>Hydrating Serum | MockStore</title></head>
<body>
  <main>
    <h1 class="product-name">Hydrating Serum</h1>
    <div class="product-gallery">
      <img data-zoom-image="/img/serum-zoom-2000.jpg" src="/img/serum-small.jpg" alt="Serum">
      <img src="/img/serum-zoom-2000.jpg" alt="Serum duplicate">
      <img src="/icons/payment-visa.svg" alt="Visa">
    </div>
  </main>
</body>
</html>"""
        if path == "/p/sunscreen-gel":
            return """<!DOCTYPE html>
<html lang="id">
<head><title>Sunscreen Gel SPF50 | MockStore</title></head>
<body>
  <main>
    <h1 class="product-name">Sunscreen Gel SPF50</h1>
    <select name="variant_size">
      <option value="">Pilih Ukuran</option>
      <option value="30ml">30 ml</option>
      <option value="50ml">50 ml</option>
    </select>
    <div class="product-gallery" id="ss-gallery">
      <img src="/img/sunscreen-30ml.jpg" alt="30ml">
    </div>
  </main>
  <script>
    document.querySelector('select[name="variant_size"]').addEventListener('change', (e) => {
      const val = e.target.value;
      const g = document.getElementById('ss-gallery');
      g.innerHTML = `<img src="/img/sunscreen-${val}.jpg" alt="${val}">`;
    });
  </script>
</body>
</html>"""
        return None


class MockEcommerceServer:
    """Context manager spinning up a background ThreadingHTTPServer on localhost."""

    def __init__(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), MockStoreHandler)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "MockEcommerceServer":
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.server.shutdown()
        self.server.server_close()
