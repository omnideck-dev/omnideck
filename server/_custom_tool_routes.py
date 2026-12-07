"""HTTP routes for inspecting and deleting custom tools."""

from __future__ import annotations

from typing import TYPE_CHECKING

from aiohttp import web

from tools import CustomToolRegistry

if TYPE_CHECKING:  # pragma: no cover - typing only
    from aiohttp.web_request import Request
    from aiohttp.web_response import Response


def register_custom_tool_routes(app: web.Application, custom_tools: CustomToolRegistry) -> None:
    """Register custom-tool HTTP routes."""

    async def list_custom_tools_handler(_request: Request) -> Response:
        data = [
            {
                "id": tool.id,
                "name": tool.name,
                "description": tool.description,
                "type": tool.type,
                "language": tool.language,
                "tags": tool.tags,
                "created_at": tool.created_at,
            }
            for tool in custom_tools.list_tools()
        ]
        return web.json_response(data)

    async def delete_custom_tool_handler(request: Request) -> Response:
        name = request.match_info["name"]
        if not custom_tools.delete_tool(name):
            return web.json_response({"error": f"Tool '{name}' not found"}, status=404)
        return web.Response(status=204)

    app.router.add_route("GET", "/api/custom-tools", list_custom_tools_handler)
    app.router.add_route("DELETE", "/api/custom-tools/{name}", delete_custom_tool_handler)


__all__ = ["register_custom_tool_routes"]
