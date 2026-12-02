"""Lightweight team access-password session authentication via HMAC-signed HttpOnly cookies."""

from __future__ import annotations

import hashlib
import hmac
import os
import time

from fastapi import HTTPException, Request, Response

SESSION_COOKIE_NAME = "bk_team_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600


def get_team_password() -> str:
    return (os.environ.get("TEAM_ACCESS_PASSWORD") or "").strip()


def is_auth_required() -> bool:
    return bool(get_team_password())


def _signing_secret() -> bytes:
    custom = (os.environ.get("AUTH_SECRET") or "").strip()
    if custom:
        return custom.encode("utf-8")
    pw = get_team_password()
    return hashlib.sha256(f"{pw}|beautykendari-catalog-v2".encode("utf-8")).digest()


def create_session_token(ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
    exp = int(time.time()) + ttl_seconds
    payload = str(exp)
    sig = hmac.new(_signing_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session_token(token: str) -> bool:
    if not is_auth_required():
        return True
    raw = (token or "").strip()
    if "." not in raw:
        return False
    payload, sig = raw.split(".", 1)
    if not payload.isdigit():
        return False
    if int(payload) < int(time.time()):
        return False
    expected_sig = hmac.new(_signing_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected_sig)


def is_request_authenticated(request: Request) -> bool:
    if not is_auth_required():
        return True
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    return verify_session_token(token)


def require_team_auth(request: Request) -> None:
    if not is_request_authenticated(request):
        raise HTTPException(status_code=401, detail="Autentikasi tim diperlukan.")


def set_session_cookie(response: Response, request: Request) -> None:
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=create_session_token(),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
