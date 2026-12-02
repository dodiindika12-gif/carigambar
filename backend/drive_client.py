"""Lightweight Google Drive REST v3 uploader using pure httpx (Vercel serverless safe)."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from typing import Any

import httpx

DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"

_token_cache: dict[str, Any] = {"access_token": "", "expires_at": 0.0}


def get_drive_config_status() -> dict[str, Any]:
    """Return whether Google Drive OAuth credentials are configured via environment variables."""
    client_id = (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()
    refresh_token = (os.environ.get("GOOGLE_REFRESH_TOKEN") or "").strip()
    parent_folder_id = (os.environ.get("GOOGLE_DRIVE_PARENT_FOLDER_ID") or "").strip()
    configured = bool(client_id and client_secret and refresh_token)
    return {
        "configured": configured,
        "has_parent_folder": bool(parent_folder_id),
        "parent_folder_id": parent_folder_id,
    }


async def get_google_access_token(client: httpx.AsyncClient, force_refresh: bool = False) -> str:
    """Exchange GOOGLE_REFRESH_TOKEN for a short-lived Google Drive access token."""
    now = time.monotonic()
    if not force_refresh and _token_cache["access_token"] and now < float(_token_cache["expires_at"]):
        return str(_token_cache["access_token"])

    client_id = (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()
    refresh_token = (os.environ.get("GOOGLE_REFRESH_TOKEN") or "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError(
            "Konfigurasi Google Drive belum lengkap. Set GOOGLE_CLIENT_ID, "
            "GOOGLE_CLIENT_SECRET, dan GOOGLE_REFRESH_TOKEN di Environment Variables."
        )

    resp = await client.post(
        OAUTH_TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=15.0,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Gagal memperoleh akses token Google Drive (HTTP {resp.status_code}): {resp.text[:300]}")

    payload = resp.json()
    token = str(payload.get("access_token") or "")
    if not token:
        raise RuntimeError("Response OAuth Google tidak menyertakan access_token.")
    expires_in = int(payload.get("expires_in") or 3500)
    _token_cache["access_token"] = token
    _token_cache["expires_at"] = now + max(expires_in - 90, 60)
    return token


async def _drive_request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    **kwargs: Any,
) -> httpx.Response:
    """Execute Google Drive API request with OAuth token refresh and rate-limit backoff."""
    last_resp: httpx.Response | None = None
    last_exc: Exception | None = None
    base_headers = dict(kwargs.pop("headers", {}) or {})
    for attempt in range(1, 5):
        try:
            token = await get_google_access_token(
                client,
                force_refresh=(attempt == 2 and last_resp is not None and last_resp.status_code == 401),
            )
            headers = dict(base_headers)
            headers["Authorization"] = f"Bearer {token}"
            resp = await client.request(method, url, headers=headers, **kwargs)
            last_resp = resp
            if resp.status_code in (200, 201):
                return resp
            if resp.status_code == 401 and attempt == 1:
                await get_google_access_token(client, force_refresh=True)
                continue
            if resp.status_code in (403, 429, 500, 502, 503, 504):
                wait = min(1.5 * (2 ** (attempt - 1)), 12.0)
                await asyncio.sleep(wait)
                continue
            break
        except httpx.HTTPError as exc:
            last_exc = exc
            await asyncio.sleep(min(1.5 * attempt, 6.0))

    status = last_resp.status_code if last_resp is not None else "ERR"
    body = last_resp.text[:400] if last_resp is not None else str(last_exc or "")
    raise RuntimeError(f"Google Drive API error (HTTP {status}): {body}")


async def ensure_public_folder(folder_name: str, parent_folder_id: str = "") -> dict[str, str]:
    """Create a Google Drive folder and share it publicly ('anyone' reader)."""
    clean_name = (folder_name or "").strip() or "BeautyKendari_Batch_1x1"
    parent = (parent_folder_id or os.environ.get("GOOGLE_DRIVE_PARENT_FOLDER_ID") or "").strip()

    metadata: dict[str, Any] = {
        "name": clean_name,
        "mimeType": "application/vnd.google-apps.folder",
    }
    if parent:
        metadata["parents"] = [parent]

    async with httpx.AsyncClient(timeout=25.0) as client:
        create_resp = await _drive_request_with_retry(
            client,
            "POST",
            f"{DRIVE_FILES_URL}?supportsAllDrives=true&fields=id,name,webViewLink",
            json=metadata,
        )
        folder = create_resp.json()
        folder_id = str(folder["id"])

        await _drive_request_with_retry(
            client,
            "POST",
            f"{DRIVE_FILES_URL}/{folder_id}/permissions?supportsAllDrives=true",
            json={"role": "reader", "type": "anyone"},
        )

    return {
        "folder_id": folder_id,
        "folder_name": str(folder.get("name") or clean_name),
        "folder_url": str(folder.get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}"),
    }


def _build_multipart_body(metadata: dict[str, Any], image_bytes: bytes, mime_type: str) -> tuple[bytes, str]:
    boundary = f"bk_drive_{uuid.uuid4().hex}"
    meta_json = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    parts = [
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode("utf-8"),
        meta_json,
        f"\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n".encode("utf-8"),
        image_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(parts), f"multipart/related; boundary={boundary}"


async def upload_image_bytes_to_drive(
    image_bytes: bytes,
    filename: str,
    folder_id: str = "",
    mime_type: str = "image/jpeg",
    share_file_anyone: bool = True,
) -> dict[str, str]:
    """Upload image bytes to Google Drive and return direct uc?export=view image URL."""
    target_folder = (folder_id or os.environ.get("GOOGLE_DRIVE_PARENT_FOLDER_ID") or "").strip()
    metadata: dict[str, Any] = {"name": filename}
    if target_folder:
        metadata["parents"] = [target_folder]

    body, content_type = _build_multipart_body(metadata, image_bytes, mime_type)

    async with httpx.AsyncClient(timeout=35.0) as client:
        resp = await _drive_request_with_retry(
            client,
            "POST",
            f"{DRIVE_UPLOAD_URL}?uploadType=multipart&supportsAllDrives=true&fields=id,name,webViewLink",
            headers={"Content-Type": content_type},
            content=body,
        )
        uploaded = resp.json()
        file_id = str(uploaded["id"])

        if share_file_anyone and not target_folder:
            await _drive_request_with_retry(
                client,
                "POST",
                f"{DRIVE_FILES_URL}/{file_id}/permissions?supportsAllDrives=true",
                json={"role": "reader", "type": "anyone"},
            )

    direct_url = f"https://drive.google.com/uc?export=view&id={file_id}"
    return {
        "file_id": file_id,
        "name": str(uploaded.get("name") or filename),
        "direct_url": direct_url,
        "web_view_link": str(uploaded.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view"),
    }
