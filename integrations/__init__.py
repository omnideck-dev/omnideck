"""Tool integrations: catalog presets, operations, grants, and application API.

Application callers use ``IntegrationService``. Credential storage, process
lifecycle, and transport clients belong to ``brokering``.
"""

from ._connection_cache import ConnectionSnapshot, IntegrationConnection, IntegrationConnectionCache
from ._service import IntegrationService

__all__ = [
    "ConnectionSnapshot",
    "IntegrationConnection",
    "IntegrationConnectionCache",
    "IntegrationService",
]
