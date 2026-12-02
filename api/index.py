"""Vercel ASGI entrypoint exposing FastAPI application."""

from backend.app import app

__all__ = ["app"]
