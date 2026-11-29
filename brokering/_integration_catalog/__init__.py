"""Tool-integration presets.

The preset shape and broker launch contracts belong to the brokering layer.
Model-provider presets live alongside their HTTP proxy in that layer too.
"""

from ._defaults import CUSTOM_MCP, SLACK_MCP, STANDARD_INTEGRATIONS, TEST_INTEGRATION

__all__ = [
    "CUSTOM_MCP",
    "SLACK_MCP",
    "STANDARD_INTEGRATIONS",
    "TEST_INTEGRATION",
]
