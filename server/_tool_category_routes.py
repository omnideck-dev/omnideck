"""HTTP route handler for the tool-category catalog.

Read-only: the UI lists tool categories (what a skill can grant) with the tools
each currently grants and, for integration-backed categories, live connection
state.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping

from aiohttp import web

from integrations import ConnectionSnapshot
from tool_catalog import ToolCategory
from skills import is_restricted_tool_category
from server._integration_cache import INTEGRATION_CACHE_KEY

logger = logging.getLogger(__name__)


Categories = Callable[[ConnectionSnapshot], Awaitable[Mapping[str, ToolCategory]]]


async def _list_tool_categories(request: web.Request, categories_for: Categories) -> web.Response:
    categories = await categories_for(request.app[INTEGRATION_CACHE_KEY].snapshot())
    return web.json_response(
        [
            {
                "id": c.id,
                "label": c.label,
                "description": c.description,
                "tools": [t.__name__ for t in c.tools],
                "tool_count": len(c.tools),
                "connected": c.connected,
                "connection_id": c.connection_id,
                "operations": list(c.operations),
            }
            for c in categories.values()
            if not is_restricted_tool_category(c.id)
        ]
    )


def register_tool_category_routes(app: web.Application, *, categories: Categories) -> None:
    """Register the tool-category catalog route.

    Args:
        app: The application to register on.
        categories: Lists every tool category for a connection snapshot.
    """

    async def handle_list_tool_categories(request: web.Request) -> web.Response:
        """Return the gated tool-category catalog with per-category connection state."""
        return await _list_tool_categories(request, categories)

    app.router.add_route("GET", "/api/tool-categories", handle_list_tool_categories)


__all__ = ["register_tool_category_routes"]
