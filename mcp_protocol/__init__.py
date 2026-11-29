"""MCP protocol client for setup, supervisor refresh and broker execution.

This package owns protected HTTP transport, SDK OAuth state adaptation, tool
catalog discovery, the discovered operation shape and safe protocol errors.
Callers own browser interaction, credential persistence, connection lifetime
and tool permissions.
"""

from ._client import connect, discover
from ._discovery import DiscoveredOperation, mcp_operation_id, parse_discovered_operations
from ._errors import MCPFailure, MCPRequestError, mcp_error_boundary, request_failure
from ._network import TOOL_CALL_SECONDS, mcp_http_client, validated_address
from ._oauth import OAuthStorage, PersistentOAuthProvider

__all__ = [
    "DiscoveredOperation",
    "MCPFailure",
    "MCPRequestError",
    "OAuthStorage",
    "PersistentOAuthProvider",
    "TOOL_CALL_SECONDS",
    "connect",
    "discover",
    "mcp_error_boundary",
    "mcp_http_client",
    "mcp_operation_id",
    "parse_discovered_operations",
    "request_failure",
    "validated_address",
]
