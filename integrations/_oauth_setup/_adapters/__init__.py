"""Provider protocols prepare connections without owning setup or persistence."""

from ._google import GoogleOAuthAdapter
from ._mcp import MCP_CALLBACK_PATH, MCPOAuthAdapter, callback_uri

__all__ = [
    "MCP_CALLBACK_PATH",
    "GoogleOAuthAdapter",
    "MCPOAuthAdapter",
    "callback_uri",
]
