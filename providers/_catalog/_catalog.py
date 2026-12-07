"""The provider catalog: the providers a user can connect, and what each one needs."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from .._types import RequestFormat
from ._aperture import normalize_aperture_url

FieldRule = Literal["required", "optional", "none"]


@dataclass(frozen=True)
class Provider:
    """One service a user can connect that provides LLMs."""

    name: str
    label: str
    description: str
    icon: str
    request_format: RequestFormat | None
    base_url: FieldRule
    api_key: FieldRule
    key_hint: str | None = None
    url_hint: str | None = None
    enabled_setting: str | None = None
    normalize_url: Callable[[str], str] | None = None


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


def provider_available(name: str, settings: Mapping[str, Any]) -> bool:
    """Whether *name* is a known provider whose settings switch, if any, is on in *settings*."""
    provider = ProviderCatalog.get(name)
    if provider is None:
        return False
    return provider.enabled_setting is None or settings.get(provider.enabled_setting) is True


def available_providers(settings: Mapping[str, Any]) -> list[Provider]:
    """Return the providers a user can connect with *settings*, in display order."""
    return [entry for entry in _ENTRIES if provider_available(entry.name, settings)]


def normalize_base_url(name: str, base_url: str) -> str:
    """Return *base_url* cleaned up the way the provider expects.

    Raises:
        ValueError: The provider cannot use this URL.
    """
    normalize = get_provider(name).normalize_url
    return normalize(base_url) if normalize else base_url
