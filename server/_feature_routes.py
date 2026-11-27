"""HTTP route handlers for feature flags."""

from aiohttp import web

from settings import load_config
from server._stores import SETTINGS_KEY


async def handle_features(request: web.Request) -> web.Response:
    """Return enabled feature flags for the UI."""
    features = load_config().features
    settings = request.app[SETTINGS_KEY]
    return web.json_response({
        "desktop": features.desktop,
        "custom_tools": settings.custom_tools_enabled(),
        "custom_apps": settings.custom_apps_enabled(),
        "goals": settings.goals_enabled(),
    })


def register_feature_routes(app: web.Application) -> None:
    """Register feature flag routes on the application."""
    app.router.add_route("GET", "/api/features", handle_features)


__all__ = ["register_feature_routes"]
