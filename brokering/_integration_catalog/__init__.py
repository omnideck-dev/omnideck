"""Tool-integration presets.

The preset shape and broker launch contracts belong to the brokering layer.
Model-provider presets live alongside their HTTP proxy in that layer too.
"""

from ._defaults import CUSTOM_MCP, MCP_DRIVER, SLACK_MCP, STANDARD_INTEGRATIONS, TEST_INTEGRATION
from ._slack import slack_app_manifest

__all__ = [
    "CUSTOM_MCP",
    "MCP_DRIVER",
    "SLACK_MCP",
    "STANDARD_INTEGRATIONS",
    "TEST_INTEGRATION",
    "slack_app_manifest",
]
