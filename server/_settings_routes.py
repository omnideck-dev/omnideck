"""HTTP route handlers for the application settings API."""

from __future__ import annotations

import json
import logging

from aiohttp import web
from pydantic import ValidationError

from server._goals import disable_goals, enable_goals
from server._provider_lookup import PROVIDERS_KEY
from server._setup import mark_ready
from server._stores import SETTINGS_KEY
from settings import SettingsUpdate
from utility_models import OUTPUT_CAPS

logger = logging.getLogger(__name__)


def _settings_view(settings: dict[str, object]) -> dict[str, object]:
    """Settings plus read-only values the settings screen displays."""
    return {**settings, "utility_output_caps": OUTPUT_CAPS}


async def handle_get_settings(request: web.Request) -> web.Response:
    """Return all application settings."""
    return web.json_response(_settings_view(request.app[SETTINGS_KEY].load()))


async def handle_update_settings(request: web.Request) -> web.Response:
    """Update application settings (partial merge)."""
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "Invalid JSON"}, status=400)

    if not isinstance(body, dict):
        return web.json_response({"error": "Request body must be a JSON object"}, status=400)

    try:
        update = SettingsUpdate(**body)
    except ValidationError as exc:
        logger.warning("Invalid settings update: %s", exc)
        return web.json_response({"error": "Unknown or invalid settings field"}, status=400)

    settings = request.app[SETTINGS_KEY]
    was_complete = settings.load().get("setup_complete", False)
    saved = settings.save(update.model_dump(exclude_unset=True))
    if "goals_enabled" in update.model_fields_set:
        if saved.get("goals_enabled") is True:
            enable_goals(request.app)
        else:
            disable_goals(request.app)

    # If a direct provider's connection details changed, drop the cached
    # provider instances so the next request re-creates them.
    if "direct_providers" in update.model_fields_set:
        request.app[PROVIDERS_KEY].reset_client()

    if not was_complete and saved.get("setup_complete"):
        mark_ready(request.app, settings)

    return web.json_response(_settings_view(saved))


def register_settings_routes(app: web.Application) -> None:
    """Register settings API routes."""
    app.router.add_route("GET", "/api/settings", handle_get_settings)
    app.router.add_route("PUT", "/api/settings", handle_update_settings)
