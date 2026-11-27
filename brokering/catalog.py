"""Catalog entry types and the checks the supervisor runs on a catalog.

Building the default catalog needs the integration presets, which sit above
this package. Only the supervisor's startup code builds it.
"""

from __future__ import annotations

from typing import TypeAlias

from ._catalog_validation import validate_catalog, validate_host_path_bindings
from .brokers.llm_proxy.catalog import ModelProviderCatalogEntry
from .catalog_types import IntegrationCatalogEntry

CatalogEntry: TypeAlias = IntegrationCatalogEntry | ModelProviderCatalogEntry

__all__ = [
    "CatalogEntry",
    "validate_catalog",
    "validate_host_path_bindings",
]
