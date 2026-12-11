"""An integration cache for runs that never discover integrations."""

from pathlib import Path

from integrations import IntegrationConnectionCache, IntegrationService


def no_integrations() -> IntegrationConnectionCache:
    """A cache that is never started, so every run sees no connections."""
    return IntegrationConnectionCache(IntegrationService(Path("/unused")))
