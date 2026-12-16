"""The client for one connected provider."""

import logging
from collections.abc import AsyncGenerator, Callable, Mapping
from typing import Any, Protocol

from ._model_info import ModelInfo, request_thinking_level
from ._types import ChatDelta, ChatResponse, ProviderError, RequestFormat

logger = logging.getLogger(__name__)

_THINKING_LEVEL_OPTIONS = ("reasoning_effort", "thinking_budget")


class ModelLister(Protocol):
    """Reports the models a provider offers."""

    async def list_models(self) -> list[ModelInfo]:
        """Return available models with metadata."""
        ...

    def invalidate_model_cache(self) -> None:
        """Clear cached model metadata."""
        ...


class FormatApi(ModelLister, Protocol):
    """Sends requests in one request format."""

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[Callable[..., Any]] | None = None,
        options: dict[str, Any] | None = None,
        think: bool = False,
        model_info: ModelInfo,
    ) -> ChatResponse:
        """Send a chat request and return a normalized response."""
        ...

    def chat_stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[Callable[..., Any]] | None = None,
        options: dict[str, Any] | None = None,
        think: bool = False,
        model_info: ModelInfo,
    ) -> AsyncGenerator[ChatDelta | ChatResponse, None]:
        """Stream token deltas followed by a final ChatResponse."""
        ...


class ProviderClient:
    """Talks to one connected provider.

    Each model names its request format. A request goes to the format API for
    that model's format.
    """

    def __init__(self, models: ModelLister, apis: Mapping[RequestFormat, FormatApi]) -> None:
        self._models = models
        self._apis = dict(apis)

    async def list_models(self) -> list[ModelInfo]:
        """Return the provider's models, each with its request format."""
        return await self._models.list_models()

    async def find_model(self, model: str) -> ModelInfo | None:
        try:
            return await self._listed_model(model)
        except ProviderError:
            logger.debug("Could not list models while looking up %s", model, exc_info=True)
            return None

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[Callable[..., Any]] | None = None,
        options: dict[str, Any] | None = None,
        think: bool = False,
        model_info: ModelInfo | None = None,
    ) -> ChatResponse:
        """Send a chat request and return a normalized response."""
        api, info = await self._route(model, model_info)
        think, options = _request_settings(info, options or {}, think)
        return await api.chat(
            model=model,
            messages=messages,
            tools=tools,
            options=options,
            think=think,
            model_info=info,
        )

    async def chat_stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[Callable[..., Any]] | None = None,
        options: dict[str, Any] | None = None,
        think: bool = False,
        model_info: ModelInfo | None = None,
    ) -> AsyncGenerator[ChatDelta | ChatResponse, None]:
        """Stream token deltas followed by a final ChatResponse."""
        api, info = await self._route(model, model_info)
        think, options = _request_settings(info, options or {}, think)
        async for event in api.chat_stream(
            model=model,
            messages=messages,
            tools=tools,
            options=options,
            think=think,
            model_info=info,
        ):
            yield event

    def invalidate_model_cache(self) -> None:
        """Clear cached model metadata."""
        self._models.invalidate_model_cache()
        for api in self._apis.values():
            if api is not self._models:
                api.invalidate_model_cache()

    async def _route(self, model: str, model_info: ModelInfo | None) -> tuple[FormatApi, ModelInfo]:
        info = model_info or await self._model_details(model)
        api = self._apis.get(info.request_format) if info else None
        if info is None or api is None:
            raise ProviderError(
                f"Model {model!r} is not available through a supported request format on this provider. "
                "Refresh the model list."
            )
        return api, info

    async def _model_details(self, model: str) -> ModelInfo | None:
        if len(self._apis) == 1:
            return ModelInfo.from_listing(model, next(iter(self._apis)), {})
        return await self._listed_model(model)

    async def _listed_model(self, model: str) -> ModelInfo | None:
        models = await self._models.list_models()
        return next((candidate for candidate in models if candidate.name == model), None)


def _request_settings(info: ModelInfo, options: Mapping[str, Any], think: bool) -> tuple[bool, dict[str, Any]]:
    thinks = info.thinking_required or (think and info.supports_thinking)
    resolved = {key: value for key, value in options.items() if key not in _THINKING_LEVEL_OPTIONS}
    level = request_thinking_level(info, options, think=thinks)
    if level and info.thinking_control:
        resolved[info.thinking_control] = level
    return thinks, info.accepted_options(resolved, think=thinks)
