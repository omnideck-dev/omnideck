"""Build and cache one client per connected provider."""

import logging
from pathlib import Path
from typing import Protocol

from settings import SettingsReader

from .._client import ProviderClient
from ._catalog import ProviderCatalog, provider_available
from ._connect import connect
from ._fake import FakeClient

logger = logging.getLogger(__name__)


class ProviderSource(Protocol):
    """Hands out the client for each connected provider by name."""

    def get_client(self, provider_name: str) -> ProviderClient: ...

    def reset_client(self, provider_name: str | None = None) -> None: ...


class ConnectedProviders:
    """Builds the client for each connected provider once and reuses it until reset.

    Direct providers are configured in the ``direct_providers`` setting and
    connect straight to their base URL. Every other provider is a brokered
    model-provider connection reached through its Unix socket in ``sockets_dir``.

    Args:
        settings: The user's settings, which list the direct providers and
            the switches that turn providers on.
        sockets_dir: Folder holding each brokered provider's socket.
        use_fake: Answer every provider name with the scripted fake client.
    """

    def __init__(self, settings: SettingsReader, *, sockets_dir: Path, use_fake: bool) -> None:
        self._settings = settings
        self._sockets_dir = Path(sockets_dir)
        self._use_fake = use_fake
        self._cache: dict[str, ProviderClient] = {}

    def get_client(self, provider_name: str) -> ProviderClient:
        """Return the client for ``provider_name``, building it on first use."""
        cached = self._cache.get(provider_name)
        if cached is not None:
            return cached
        if provider_name not in ProviderCatalog:
            raise ValueError(f"Unknown LLM provider: {provider_name!r}. Available: {sorted(ProviderCatalog)}")
        client = self._fake_client(provider_name) if self._use_fake else self._create_client(provider_name)
        self._cache[provider_name] = client
        return client

    def reset_client(self, provider_name: str | None = None) -> None:
        """Forget one cached client, or all of them, so the next use rebuilds it."""
        if provider_name is None:
            self._cache.clear()
        else:
            self._cache.pop(provider_name, None)

    def _default_agent(self) -> str:
        return str(self._settings.load().get("default_agent") or "omnideck")

    def _fake_client(self, provider_name: str) -> ProviderClient:
        fake = FakeClient(ProviderCatalog[provider_name].request_format, default_profile=self._default_agent)
        logger.info("Using FakeClient for %r", provider_name)
        return ProviderClient(fake, {fake.request_format: fake})

    def _create_client(self, provider_name: str) -> ProviderClient:
        provider = ProviderCatalog[provider_name]
        settings = self._settings.load()
        if not provider_available(provider_name, settings):
            raise ValueError(f"Provider {provider_name!r} is turned off in Settings")

        direct = settings.get("direct_providers", {}).get(provider_name)
        if direct and direct.get("base_url"):
            client = connect(provider, base_url=direct["base_url"])
            logger.info("Initialized LLM provider: %s (direct, %s)", provider_name, direct["base_url"])
            return client

        proxy_socket = self._sockets_dir / f"llm_{provider_name}.sock"
        if proxy_socket.exists():
            client = connect(provider, proxy_socket=proxy_socket)
            logger.info("Initialized LLM provider: %s (via broker at %s)", provider_name, proxy_socket)
            return client

        msg = f"Provider {provider_name!r} is not configured — add it on the Providers page"
        raise ValueError(msg)
