"""Interactive OAuth sign-in that prepares a connection for the supervisor to save."""

from ._adapters import MCP_CALLBACK_PATH, GoogleOAuthAdapter, MCPOAuthAdapter, callback_uri
from ._callback import CallbackReply, OAuthCallback
from ._coordinator import OAuthSetupCoordinator
from ._models import NewConnection, Reconnect

__all__ = [
    "MCP_CALLBACK_PATH",
    "CallbackReply",
    "GoogleOAuthAdapter",
    "MCPOAuthAdapter",
    "NewConnection",
    "OAuthCallback",
    "OAuthSetupCoordinator",
    "Reconnect",
    "callback_uri",
]
