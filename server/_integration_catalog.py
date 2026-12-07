"""Server composition key for the catalog of integrations a user can connect."""

from collections.abc import Mapping

from aiohttp import web

from integration_catalog import IntegrationCatalogEntry

IntegrationCatalog = Mapping[str, IntegrationCatalogEntry]

INTEGRATION_CATALOG_KEY: web.AppKey[IntegrationCatalog] = web.AppKey("integration_catalog")
