"""HTTP route handlers for feature flags."""

from aiohttp import web

from server._stores import SETTINGS_KEY

DESKTOP_ENABLED_KEY: web.AppKey[bool] = web.AppKey("desktop_enabled", bool)


async def handle_features(request: web.Request) -> web.Response:
    """Return enabled feature flags for the UI."""
    settings = request.app[SETTINGS_KEY]
    return web.json_response({
        "desktop": request.app[DESKTOP_ENABLED_KEY],
        "custom_tools": settings.custom_tools_enabled(),
        "custom_apps": settings.custom_apps_enabled(),
        "goals": settings.goals_enabled(),
    })


def register_feature_routes(app: web.Application, *, desktop_enabled: bool) -> None:
    """Register feature flag routes on the application."""
    app[DESKTOP_ENABLED_KEY] = desktop_enabled
    app.router.add_route("GET", "/api/features", handle_features)


__all__ = ["register_feature_routes"]
