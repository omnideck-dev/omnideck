"""The default process catalog: integration presets plus model-provider presets.

This is the one module in the brokering layer allowed to read the integration
presets. The supervisor process starts here, so it is where the two meet.
"""

from __future__ import annotations

from brokering.brokers.llm_proxy.catalog import model_provider_catalog
from brokering.catalog import CatalogEntry
from integrations.catalog import build_integration_catalog


def build_default_catalog(*, include_test_integrations: bool | None = None) -> dict[str, CatalogEntry]:
    """Build both connection catalogs, preserving the development-only gate."""
    return {
        **build_integration_catalog(include_test_integrations=include_test_integrations),
        **model_provider_catalog(),
    }


DEFAULT_CATALOG = build_default_catalog()

__all__ = ["DEFAULT_CATALOG", "build_default_catalog"]
