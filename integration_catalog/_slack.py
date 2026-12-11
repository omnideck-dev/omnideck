"""Slack preset policy; the remote MCP broker remains provider-independent."""

from typing import Any

from ._catalog_types import MCPPreset

_ENDPOINT = "https://mcp.slack.com/mcp"
_ISSUER = "https://mcp.slack.com"

# Explicitly reviewed user-token scopes for Slack's full MCP tool catalog.
# Source: https://docs.slack.dev/ai/slack-mcp-server/ (2026-09-27).
# Do not replace this with all scopes returned by discovery: new upstream
# permissions must not silently broaden consent. OAuth access is separate from
# local operation grants; discovery and reconnect never select new tools.
_SCOPES = (
    "canvases:read", "canvases:write",
    "channels:history", "channels:read", "channels:write",
    "chat:write", "emoji:read", "files:read", "files:write",
    "groups:history", "groups:read", "groups:write",
    "im:history", "im:read", "im:write",
    "lists:read", "lists:write",
    "mpim:history", "mpim:read", "mpim:write",
    "reactions:read", "reactions:write",
    "search:read.files", "search:read.im", "search:read.mpim",
    "search:read.private", "search:read.public", "search:read.users",
    "users:read", "users:read.email",
)


def _manifest(redirect_uri: str) -> dict[str, Any]:
    """Build the internal-app template with this installation's callback."""
    return {
        "display_information": {"name": "omnideck", "description": "Connect your workspace to omnideck"},
        "oauth_config": {
            "redirect_urls": [redirect_uri], "pkce_enabled": True,
            "scopes": {"user": list(_SCOPES)},
        },
        "settings": {"token_rotation_enabled": True, "is_mcp_enabled": True},
    }


SLACK_MCP_PRESET = MCPPreset(
    endpoint=_ENDPOINT,
    issuer=_ISSUER,
    scopes=_SCOPES,
    client_id_pattern=r"[0-9]+\.[0-9]+",
    client_id_help="Enter the Client ID from your internal Slack app’s Basic Information page.",
    manifest=_manifest,
)
