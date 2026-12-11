"""The union of every catalog entry kind."""

from __future__ import annotations

from ._catalog_types import IntegrationCatalogEntry
from ._model_provider_catalog import ModelProviderCatalogEntry

type CatalogEntry = IntegrationCatalogEntry | ModelProviderCatalogEntry
