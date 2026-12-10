from collections.abc import Callable
from pathlib import Path

from ._protocol import Provider


def _ollama() -> type[Provider]:
    from ._ollama import OllamaProvider

    return OllamaProvider


def _openai_responses() -> type[Provider]:
    from ._openai_responses import OpenAIResponsesProvider

    return OpenAIResponsesProvider


def _openai_compatible() -> type[Provider]:
    from ._openai import OpenAIProvider

    return OpenAIProvider


def _anthropic() -> type[Provider]:
    from ._anthropic import AnthropicProvider

    return AnthropicProvider


def _brokered_openai_responses(proxy_socket: Path) -> Provider:
    from ._openai_responses import OpenAIResponsesProvider

    return OpenAIResponsesProvider(proxy_socket=proxy_socket)


def _brokered_openai_compatible(proxy_socket: Path) -> Provider:
    from ._openai import OpenAIProvider

    return OpenAIProvider(proxy_socket=proxy_socket)


def _brokered_anthropic(proxy_socket: Path) -> Provider:
    from ._anthropic import AnthropicProvider

    return AnthropicProvider(proxy_socket=proxy_socket)


_ADAPTERS: dict[str, Callable[[], type[Provider]]] = {
    "ollama": _ollama,
    "openai": _openai_responses,
    "openai_compat": _openai_compatible,
    "openrouter": _openai_compatible,
    "anthropic": _anthropic,
}

_BROKERED: dict[str, Callable[[Path], Provider]] = {
    "openai": _brokered_openai_responses,
    "openai_compat": _brokered_openai_compatible,
    "openrouter": _brokered_openai_compatible,
    "anthropic": _brokered_anthropic,
}


def provider_adapter_names() -> frozenset[str]:
    """Return the provider names that have a built-in adapter."""
    return frozenset(_ADAPTERS)


def provider_adapter(provider_name: str) -> type[Provider] | None:
    """Import and return the adapter class for a provider name, or None when there is none."""
    load = _ADAPTERS.get(provider_name)
    return load() if load is not None else None


def brokered_provider(provider_name: str, proxy_socket: Path) -> Provider | None:
    """Return a provider that sends requests through its broker socket, or None when it has no broker."""
    build = _BROKERED.get(provider_name)
    return build(proxy_socket) if build is not None else None
