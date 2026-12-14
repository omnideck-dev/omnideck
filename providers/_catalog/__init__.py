"""The provider catalog: the providers a user can connect, and the clients for connected ones."""

from ._catalog import (
    FieldRule,
    Provider,
    ProviderCatalog,
    available_providers,
    provider_available,
)
from ._connect import connect
from ._fake import FakeClient
from ._registry import ConnectedProviders, ProviderSource

__all__ = [
    "ConnectedProviders",
    "FakeClient",
    "FieldRule",
    "Provider",
    "ProviderCatalog",
    "ProviderSource",
    "available_providers",
    "connect",
    "provider_available",
]
