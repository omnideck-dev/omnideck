"""Provider protocols prepare connections without owning setup or persistence."""

from ._google import GOOGLE_AUTH_URI, GOOGLE_TOKEN_URI, GoogleOAuthAdapter
from ._mcp import MCPOAuthAdapter, MCP_CALLBACK_PATH, callback_uri

__all__ = [
    "GOOGLE_AUTH_URI",
    "GOOGLE_TOKEN_URI",
    "GoogleOAuthAdapter",
    "MCPOAuthAdapter",
    "MCP_CALLBACK_PATH",
    "callback_uri",
]
