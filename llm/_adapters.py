import importlib
from typing import cast

from ._protocol import Provider

_ADAPTER_PATHS: dict[str, str] = {
    "ollama": "llm._ollama:OllamaProvider",
    "openai": "llm._openai_responses:OpenAIResponsesProvider",
    "openai_compat": "llm._openai:OpenAIProvider",
    "openrouter": "llm._openai:OpenAIProvider",
    "anthropic": "llm._anthropic:AnthropicProvider",
}


def provider_adapter_names() -> frozenset[str]:
    """Return the provider names that have a built-in adapter."""
    return frozenset(_ADAPTER_PATHS)


def provider_adapter(provider_name: str) -> type[Provider] | None:
    """Import and return the adapter class for a provider name, or None when there is none."""
    path = _ADAPTER_PATHS.get(provider_name)
    if path is None:
        return None
    module_path, cls_name = path.rsplit(":", 1)
    return cast(type[Provider], getattr(importlib.import_module(module_path), cls_name))
