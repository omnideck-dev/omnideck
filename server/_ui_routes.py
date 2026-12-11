"""HTTP routes for serving the browser application's static assets."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from aiohttp import web

if TYPE_CHECKING:  # pragma: no cover - typing only
    from aiohttp.web_request import Request
    from aiohttp.web_response import StreamResponse

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
UI_DIST_DIR = Path(__file__).parent / "ui" / "dist"
UI_DIST_KEY: web.AppKey[Path] = web.AppKey("ui_dist_dir", Path)
CUSTOM_CSS_KEY: web.AppKey[Path] = web.AppKey("custom_css", Path)


def _ensure_custom_css(path: Path) -> None:
    """Ship a blank custom.css on disk so users have a stable place for overrides."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")


async def custom_css_handler(request: Request) -> StreamResponse:
    """Serve the user's editable custom.css, creating it blank if missing."""
    path = request.app[CUSTOM_CSS_KEY]
    _ensure_custom_css(path)
    return web.FileResponse(path, headers={"Cache-Control": "no-cache"})


async def _ensure_custom_css_on_startup(app: web.Application) -> None:
    """Seed the default custom.css once the app actually starts.

    Deferred to on_startup rather than done eagerly in register_ui_routes, so
    constructing an app (e.g. in tests that never start it) doesn't touch the
    state directory. Data migrations are handled separately by container bootstrap.
    """
    _ensure_custom_css(app[CUSTOM_CSS_KEY])


async def index_handler(request: Request) -> StreamResponse:
    """Serve a revalidated SPA entry point so deployments load current assets."""
    index_path = request.app[UI_DIST_KEY] / "index.html"
    if not index_path.is_file():
        logger.warning("UI index not found: %s", index_path)
        return web.Response(
            text="<h1>File not found</h1>",
            content_type="text/html",
            status=404,
        )
    return web.FileResponse(index_path, headers={"Cache-Control": "no-cache"})


async def manifest_handler(request: Request) -> StreamResponse:
    """Serve the PWA manifest, which the built dist/ root isn't otherwise routed."""
    manifest_path = request.app[UI_DIST_KEY] / "manifest.webmanifest"
    if not manifest_path.is_file():
        logger.warning("UI manifest not found: %s", manifest_path)
        return web.Response(
            text="<h1>File not found</h1>",
            content_type="text/html",
            status=404,
        )
    return web.FileResponse(manifest_path, headers={"Cache-Control": "no-cache"})


def register_ui_routes(app: web.Application, *, dist_dir: Path, custom_css: Path) -> None:
    """Register the SPA entry point, the user's custom.css and static asset directories."""
    app[UI_DIST_KEY] = dist_dir
    app[CUSTOM_CSS_KEY] = custom_css
    app.router.add_route("GET", "/", index_handler)
    app.router.add_route("GET", "/custom.css", custom_css_handler)
    app.router.add_route("GET", "/manifest.webmanifest", manifest_handler)
    app.on_startup.append(_ensure_custom_css_on_startup)
    if dist_dir.exists():
        app.router.add_static("/assets", dist_dir / "assets", show_index=False)
    if STATIC_DIR.exists():
        app.router.add_static("/static", STATIC_DIR, show_index=False)


__all__ = ["register_ui_routes"]
