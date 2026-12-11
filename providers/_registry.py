"""Configured provider selection for the OmniDeck application."""

import logging
from pathlib import Path
from typing import Protocol

from llm import LLMConfig, Provider, brokered_provider, provider_adapter, provider_adapter_names
from settings import SettingsReader

from ._fake import FakeProvider

logger = logging.getLogger(__name__)


class ProviderSource(Protocol):
    """Hands out configured LLM provider clients by name."""

    def get(self, provider_name: str) -> Provider: ...

    def reset(self, provider_name: str | None = None) -> None: ...


class ProviderRegistry:
    """Builds each configured provider client once and reuses it until reset.

    Direct providers (Ollama, no-auth OpenAI-compatible) are configured in the
    ``direct_providers`` setting and connect straight to their base URL. Every
    other provider is a brokered model-provider connection reached through its
    Unix socket in ``sockets_dir``.

    Args:
        settings: The user's settings, which list the direct providers.
        sockets_dir: Folder holding each brokered provider's socket.
        use_fake: Answer every provider name with the scripted fake provider.
    """

    def __init__(self, settings: SettingsReader, *, sockets_dir: Path, use_fake: bool) -> None:
        self._settings = settings
        self._sockets_dir = Path(sockets_dir)
        self._use_fake = use_fake
        self._cache: dict[str, Provider] = {}

    def get(self, provider_name: str) -> Provider:
        """Return the client for ``provider_name``, building it on first use."""
        cached = self._cache.get(provider_name)
        if cached is not None:
            return cached
        instance = self._create(provider_name)
        self._cache[provider_name] = instance
        return instance

    def reset(self, provider_name: str | None = None) -> None:
        """Forget one cached client, or all of them, so the next use rebuilds it."""
        if provider_name is None:
            self._cache.clear()
        else:
            self._cache.pop(provider_name, None)

    def _default_agent(self) -> str:
        return str(self._settings.load().get("default_agent") or "omnideck")

    def _create(self, provider_name: str) -> Provider:
        if self._use_fake:
            logger.info("Using FakeProvider for %r", provider_name)
            return FakeProvider(default_profile=self._default_agent)
        cls = provider_adapter(provider_name)
        if cls is None:
            msg = f"Unknown LLM provider: {provider_name!r}. Available: {sorted(provider_adapter_names())}"
            raise ValueError(msg)

        direct = self._settings.load().get("direct_providers", {}).get(provider_name)
        if direct and direct.get("base_url"):
            instance = cls.from_config(LLMConfig(provider=provider_name, base_url=direct["base_url"]))
            logger.info("Initialized LLM provider: %s (direct, %s)", provider_name, direct["base_url"])
            return instance

        proxy_socket = self._sockets_dir / f"llm_{provider_name}.sock"
        brokered = brokered_provider(provider_name, proxy_socket) if proxy_socket.exists() else None
        if brokered is not None:
            logger.info("Initialized LLM provider: %s (via broker at %s)", provider_name, proxy_socket)
            return brokered

        msg = f"Provider {provider_name!r} is not configured — add it on the Providers page"
        raise ValueError(msg)


__all__ = ["ProviderRegistry", "ProviderSource"]
