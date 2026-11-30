"""Application keys and callback paths shared by the OAuth setup route families."""

from aiohttp import web

from ._coordinator import OAuthSetupCoordinator

SETUP_KEY = web.AppKey("oauth_setup", OAuthSetupCoordinator)
MCP_REDIRECT_KEY = web.AppKey("mcp_redirect_uri", str)
GOOGLE_CALLBACK_PATH = "/api/integrations/oauth/callback"
