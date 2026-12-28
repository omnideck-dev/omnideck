from __future__ import annotations

from typing import Any

from aiohttp import web


def ollama_app(models: dict[str, dict[str, Any]]) -> web.Application:
    async def tags(_request: web.Request) -> web.Response:
        return web.json_response({"models": [{"model": name} for name in models]})

    async def show(request: web.Request) -> web.Response:
        return web.json_response(models[(await request.json())["model"]])

    app = web.Application()
    app.router.add_get("/api/tags", tags)
    app.router.add_post("/api/show", show)
    return app
