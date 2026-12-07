"""The union of every catalog entry kind."""

from __future__ import annotations

from typing import TypeAlias

from ._catalog_types import IntegrationCatalogEntry
from ._model_provider_catalog import ModelProviderCatalogEntry

CatalogEntry: TypeAlias = IntegrationCatalogEntry | ModelProviderCatalogEntry
