"""Interactive local helper to generate GOOGLE_REFRESH_TOKEN for Vercel Drive auto-upload."""

from __future__ import annotations

import os
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

REDIRECT_URI = "http://localhost:8765/callback"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"


def main() -> None:
    client_id = (os.environ.get("GOOGLE_CLIENT_ID") or input("GOOGLE_CLIENT_ID: ").strip()).strip()
    client_secret = (os.environ.get("GOOGLE_CLIENT_SECRET") or input("GOOGLE_CLIENT_SECRET: ").strip()).strip()
    if not client_id or not client_secret:
        print("GOOGLE_CLIENT_ID dan GOOGLE_CLIENT_SECRET wajib diisi.", file=sys.stderr)
        sys.exit(1)

    auth_code_holder: dict[str, str] = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            qs = parse_qs(parsed.query)
            if "code" in qs:
                auth_code_holder["code"] = qs["code"][0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    b"<h2>OAuth berhasil! Kembali ke terminal untuk menyalin GOOGLE_REFRESH_TOKEN.</h2>"
                )
            else:
                auth_code_holder["error"] = qs.get("error", ["unknown"])[0]
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"OAuth dibatalkan atau gagal.")

        def log_message(self, format: str, *args) -> None:
            return

    auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": DRIVE_SCOPE,
            "access_type": "offline",
            "prompt": "consent",
        }
    )

    server = HTTPServer(("127.0.0.1", 8765), CallbackHandler)
    print("\nBuka URL ini di browser untuk izin akses Google Drive (folder/file buatan aplikasi):")
    print(auth_url, "\n")
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    while "code" not in auth_code_holder and "error" not in auth_code_holder:
        server.handle_request()
    server.server_close()

    if "error" in auth_code_holder:
        print(f"OAuth gagal: {auth_code_holder['error']}", file=sys.stderr)
        sys.exit(1)

    resp = httpx.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": auth_code_holder["code"],
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        },
        timeout=20.0,
    )
    if resp.status_code != 200:
        print(f"Gagal menukar token (HTTP {resp.status_code}): {resp.text}", file=sys.stderr)
        sys.exit(1)

    data = resp.json()
    refresh_token = data.get("refresh_token", "")
    if not refresh_token:
        print("Tidak ada refresh_token pada response. Ulangi dengan prompt=consent.", file=sys.stderr)
        sys.exit(1)

    print("=== SALIN KE VERCEL ENVIRONMENT VARIABLES ===")
    print(f"GOOGLE_CLIENT_ID={client_id}")
    print(f"GOOGLE_CLIENT_SECRET={client_secret}")
    print(f"GOOGLE_REFRESH_TOKEN={refresh_token}")


if __name__ == "__main__":
    main()
