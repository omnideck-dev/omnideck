"""Build the client for one provider at one address."""

from collections.abc import Callable
from pathlib import Path

from providers import FormatApi, ProviderClient, RequestFormat
from providers.apis import ChatCompletionsApi, MessagesApi, OllamaApi, ResponsesApi

from ._aperture import connect_aperture
from ._catalog import Provider

_FORMAT_APIS: dict[RequestFormat, Callable[..., FormatApi]] = {
    "anthropic_messages": MessagesApi,
    "openai_chat": ChatCompletionsApi,
    "openai_responses": ResponsesApi,
    "ollama": OllamaApi,
}


def connect(provider: Provider, *, base_url: str | None = None, proxy_socket: Path | None = None) -> ProviderClient:
    """Return a client for *provider* reached at *base_url* or through *proxy_socket*.

    Raises:
        ValueError: The provider lists a format for each model and needs a base URL.
    """
    if provider.request_format is None:
        if base_url is None:
            raise ValueError(f"Provider {provider.name!r} needs a base URL")
        return connect_aperture(base_url)
    build_api = _FORMAT_APIS[provider.request_format]
    api = build_api(base_url=base_url) if base_url is not None else build_api(proxy_socket=proxy_socket)
    return ProviderClient(api, {provider.request_format: api})


__all__ = ["connect"]
