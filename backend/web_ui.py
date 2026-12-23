"""Serve the built web app from the engine, so one process and one address run everything."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

# Another page must not be able to frame the app and trick a person into clicking inside it.
PAGE_HEADERS = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'",
                "X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"}


def register_web_ui(api: FastAPI, dist: Path) -> bool:
    """Serve `dist` at / when `npm run build` has made it. Returns whether it did."""
    index, assets = dist / "index.html", dist / "assets"
    if not index.is_file() or not assets.is_dir():
        return False

    @api.get("/", include_in_schema=False)
    def web_app():
        return FileResponse(index, headers=PAGE_HEADERS)

    api.mount("/assets", StaticFiles(directory=assets), name="assets")
    return True
