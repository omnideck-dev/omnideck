"""Tool-integration presets.

The preset shape and broker launch contracts belong to the brokering layer.
Model-provider presets live alongside their HTTP proxy in that layer too.
"""

from ._defaults import (
    MCP_DRIVER,
    TEST_INTEGRATIONS_ENV,
    build_integration_catalog,
    integration_catalog,
    test_integrations_enabled,
)
from ._slack import SLACK_MCP_ENDPOINT, SLACK_MCP_ISSUER, SLACK_MCP_SCOPES, slack_app_manifest

__all__ = [
    "MCP_DRIVER",
    "SLACK_MCP_ENDPOINT",
    "SLACK_MCP_ISSUER",
    "SLACK_MCP_SCOPES",
    "TEST_INTEGRATIONS_ENV",
    "build_integration_catalog",
    "integration_catalog",
    "slack_app_manifest",
    "test_integrations_enabled",
]
