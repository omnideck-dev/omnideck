"""Application keys and callback paths shared by the OAuth setup route families."""

from collections.abc import Callable

from aiohttp import web

from ._coordinator import OAuthSetupCoordinator
from ._models import OAuthAdapter

SETUP_KEY = web.AppKey("oauth_setup", OAuthSetupCoordinator)
MCP_REDIRECT_KEY = web.AppKey("mcp_redirect_uri", str)
MCP_ADAPTER_KEY: web.AppKey[Callable[[dict[str, str]], OAuthAdapter]] = web.AppKey("mcp_oauth_adapter")
GOOGLE_ENDPOINTS_KEY: web.AppKey[tuple[str, str]] = web.AppKey("google_oauth_endpoints")
GOOGLE_CALLBACK_PATH = "/api/integrations/oauth/callback"
