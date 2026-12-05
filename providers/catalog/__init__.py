"""The provider catalog: the providers a user can connect, and the clients for connected ones."""

from ._catalog import (
    FieldRule,
    Provider,
    ProviderCatalog,
    available_providers,
    get_provider,
    normalize_base_url,
    provider_available,
)
from ._connect import connect
from ._fake import FakeClient
from ._registry import get_client, reset_client

__all__ = [
    "FakeClient",
    "FieldRule",
    "Provider",
    "ProviderCatalog",
    "available_providers",
    "connect",
    "get_client",
    "get_provider",
    "normalize_base_url",
    "provider_available",
    "reset_client",
]
