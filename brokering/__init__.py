"""Credential brokering for tool integrations and model-provider connections.

Clients use ``call_broker`` for operation RPCs and ``call_supervisor`` for
connection management. ``Supervisor`` runs the credential vault in-process
with a caller-chosen catalog. Model traffic uses the separate HTTP LLM proxy.
Importing this package does not initialize the supervisor or load catalogs.
"""

from ._broker_client import IntegrationAuthFailed, IntegrationError, IntegrationNotConnected, IntegrationPermissionDenied, call_broker
from ._integration_catalog import CUSTOM_MCP, SLACK_MCP, STANDARD_INTEGRATIONS, TEST_INTEGRATION, slack_app_manifest
from ._model_provider_catalog import ModelProviderCatalogEntry, model_provider_catalog
from ._catalog import CatalogEntry
from ._catalog_types import IntegrationCatalogEntry, MCPPreset, OperationDisplayGroup
from ._connection_data import BrokerConnectionData
from ._discovery import DiscoveredOperation, mcp_operation_id, parse_discovered_operations
from ._drivers import BrokerDriver, HostPathBinding
from ._grants import OperationGrants
from ._mcp_protocol import MCPRequestError, OAuthStorage, PersistentOAuthProvider, discover, mcp_error_boundary, mcp_http_client, validated_address
from ._operations import OPERATIONS_BY_GROUP, operation_descriptors, operation_for_id
from ._supervisor_client import SupervisorError, call_supervisor
from ._catalog import validate_catalog, validate_host_path_bindings
from ._control import CredentialRejected, credential_command, run_with_control, update_broker_grants
from ._exit_codes import AUTH_FAIL, GENERIC_ERROR
from ._grants import normalize_operation_grants, operation_grants_from_env, operation_grants_to_env
from ._mcp_protocol import MCPFailure, TOOL_CALL_SECONDS, connect, request_failure
from ._operation_errors import UNKNOWN_OUTCOME
from ._perms import ATTACHMENT_FILE_MODE, PROCESS_UMASK, SOCKET_MODE, VAULT_FILE_MODE, disable_core_dumps
from ._rpc import RpcError, serve_rpc
from ._session_slot import BrokerSessionSlot

__all__ = [
    "ATTACHMENT_FILE_MODE",
    "AUTH_FAIL",
    "BrokerConnectionData",
    "BrokerDriver",
    "BrokerSessionSlot",
    "CUSTOM_MCP",
    "CatalogEntry",
    "CredentialRejected",
    "DiscoveredOperation",
    "GENERIC_ERROR",
    "HostPathBinding",
    "IntegrationAuthFailed",
    "IntegrationCatalogEntry",
    "IntegrationError",
    "IntegrationNotConnected",
    "IntegrationPermissionDenied",
    "MCPFailure",
    "MCPPreset",
    "MCPRequestError",
    "ModelProviderCatalogEntry",
    "OAuthStorage",
    "OPERATIONS_BY_GROUP",
    "OperationDisplayGroup",
    "OperationGrants",
    "PROCESS_UMASK",
    "PersistentOAuthProvider",
    "RpcError",
    "SLACK_MCP",
    "STANDARD_INTEGRATIONS",
    "SOCKET_MODE",
    "SupervisorError",
    "TEST_INTEGRATION",
    "TOOL_CALL_SECONDS",
    "UNKNOWN_OUTCOME",
    "VAULT_FILE_MODE",
    "call_broker",
    "call_supervisor",
    "connect",
    "credential_command",
    "disable_core_dumps",
    "discover",
    "mcp_error_boundary",
    "mcp_http_client",
    "mcp_operation_id",
    "model_provider_catalog",
    "normalize_operation_grants",
    "operation_descriptors",
    "operation_for_id",
    "operation_grants_from_env",
    "operation_grants_to_env",
    "parse_discovered_operations",
    "request_failure",
    "run_with_control",
    "serve_rpc",
    "slack_app_manifest",
    "update_broker_grants",
    "validate_catalog",
    "validate_host_path_bindings",
    "validated_address",
]
