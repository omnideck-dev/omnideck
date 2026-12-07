"""Interactive OAuth sign-in that prepares a connection for the supervisor to save."""

from ._adapters import GoogleOAuthAdapter, MCPOAuthAdapter, MCP_CALLBACK_PATH, callback_uri
from ._callback import CallbackReply, OAuthCallback
from ._coordinator import OAuthSetupCoordinator
from ._models import NewConnection, Reconnect

__all__ = [
    "CallbackReply",
    "GoogleOAuthAdapter",
    "MCPOAuthAdapter",
    "MCP_CALLBACK_PATH",
    "NewConnection",
    "OAuthCallback",
    "OAuthSetupCoordinator",
    "Reconnect",
    "callback_uri",
]
