"""The provider catalog: the providers a user can connect, and what each one needs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from providers import RequestFormat
from settings import load_settings

from ._aperture import normalize_aperture_url

# Whether the add-provider form asks for a field, and whether it must be set.
FieldRule = Literal["required", "optional", "none"]


@dataclass(frozen=True)
class Provider:
    """One service a user can connect that provides LLMs."""

    name: str
    label: str
    description: str
    # Bootstrap Icons class the provider screens show.
    icon: str
    # The request format every model of this provider uses, or None when the
    # provider lists a format for each model.
    request_format: RequestFormat | None
    base_url: FieldRule
    api_key: FieldRule
    key_hint: str | None = None
    url_hint: str | None = None
    # A settings switch that must be on before this provider shows or runs.
    enabled_setting: str | None = None
    # Cleans up a pasted base URL, raising ValueError for one the provider cannot use.
    normalize_url: Callable[[str], str] | None = None


# Display order: local first, then the managed gateway, a generic
# compatibility option, and branded cloud APIs.
_ENTRIES = (
    Provider(
        name="ollama", label="Ollama", description="Run models on your own machine",
        icon="bi-cpu", request_format="ollama", base_url="required", api_key="none",
    ),
    Provider(
        name="aperture", label="Tailscale Aperture",
        description="Discover models managed by your organization",
        icon="bi-diagram-3", request_format=None, base_url="required", api_key="none",
        enabled_setting="aperture_enabled", normalize_url=normalize_aperture_url,
    ),
    Provider(
        name="openai_compat", label="OpenAI-compatible",
        description="vLLM, LM Studio, llama.cpp, etc.",
        icon="bi-hdd-network", request_format="openai_chat", base_url="required", api_key="optional",
        url_hint="http://localhost:1234/v1",
    ),
    Provider(
        name="anthropic", label="Anthropic", description="Claude models via API",
        icon="bi-cloud", request_format="anthropic_messages", base_url="none", api_key="required",
        key_hint="sk-ant-...",
    ),
    Provider(
        name="openai", label="OpenAI", description="GPT and o-series via API",
        icon="bi-cloud", request_format="openai_responses", base_url="none", api_key="required",
        key_hint="sk-...",
    ),
    Provider(
        name="openrouter", label="OpenRouter", description="Many providers, one API",
        icon="bi-router", request_format="openai_chat", base_url="none", api_key="required",
        key_hint="sk-or-v1-...",
    ),
)

ProviderCatalog: dict[str, Provider] = {entry.name: entry for entry in _ENTRIES}


def get_provider(name: str) -> Provider:
    """Return the catalog entry for *name*.

    Raises:
        ValueError: No provider has this name.
    """
    provider = ProviderCatalog.get(name)
    if provider is None:
        raise ValueError(f"Unknown LLM provider: {name!r}. Available: {sorted(ProviderCatalog)}")
    return provider


def provider_available(name: str) -> bool:
    """Whether *name* is a known provider whose settings switch, if any, is on."""
    provider = ProviderCatalog.get(name)
    if provider is None:
        return False
    return provider.enabled_setting is None or load_settings().get(provider.enabled_setting) is True


def available_providers() -> list[Provider]:
    """Return the providers a user can connect right now, in display order."""
    return [entry for entry in _ENTRIES if provider_available(entry.name)]


def normalize_base_url(name: str, base_url: str) -> str:
    """Return *base_url* cleaned up the way the provider expects.

    Raises:
        ValueError: The provider cannot use this URL.
    """
    normalize = get_provider(name).normalize_url
    return normalize(base_url) if normalize else base_url


__all__ = [
    "FieldRule",
    "Provider",
    "ProviderCatalog",
    "available_providers",
    "get_provider",
    "normalize_base_url",
    "provider_available",
]
