"""Tests for how a provider client picks the format API for each model."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

import pytest

from providers import (
    ChatDelta,
    ChatMessage,
    ChatResponse,
    ModelInfo,
    ProviderClient,
    ProviderError,
    RequestFormat,
)

pytestmark = pytest.mark.unit


class _RecordingApi:
    def __init__(self, models: list[ModelInfo] | None = None, error: ProviderError | None = None) -> None:
        self.models = models or []
        self.error = error
        self.chat_calls: list[dict[str, Any]] = []
        self.list_calls = 0
        self.invalidations = 0

    async def chat(self, **kwargs: Any) -> ChatResponse:
        self.chat_calls.append(kwargs)
        return ChatResponse(message=ChatMessage(content="ok"), done_reason="stop")

    async def chat_stream(self, **kwargs: Any) -> AsyncGenerator[ChatDelta | ChatResponse, None]:
        self.chat_calls.append(kwargs)
        yield ChatDelta(content="o")
        yield ChatResponse(message=ChatMessage(content="ok"), done_reason="stop")

    async def list_models(self) -> list[ModelInfo]:
        self.list_calls += 1
        if self.error is not None:
            raise self.error
        return self.models

    def invalidate_model_cache(self) -> None:
        self.invalidations += 1


def _multi_format_client() -> tuple[ProviderClient, _RecordingApi, dict[RequestFormat, _RecordingApi]]:
    listing = _RecordingApi([
        ModelInfo.from_listing("claude-haiku-5-5", "anthropic_messages", {}),
        ModelInfo.from_listing("gpt-5.4", "openai_responses", {}),
    ])
    apis: dict[RequestFormat, _RecordingApi] = {
        "anthropic_messages": _RecordingApi(),
        "openai_responses": _RecordingApi(),
        "openai_chat": _RecordingApi(),
    }
    return ProviderClient(listing, apis), listing, apis


async def test_each_model_goes_to_the_api_for_its_request_format() -> None:
    client, listing, apis = _multi_format_client()

    await client.chat(model="claude-haiku-5-5", messages=[], think=True)
    events = [event async for event in client.chat_stream(model="gpt-5.4", messages=[])]

    assert apis["anthropic_messages"].chat_calls[0]["model"] == "claude-haiku-5-5"
    assert apis["anthropic_messages"].chat_calls[0]["think"] is True
    assert apis["openai_responses"].chat_calls[0]["model"] == "gpt-5.4"
    assert apis["openai_chat"].chat_calls == []
    assert isinstance(events[0], ChatDelta)


async def test_details_the_caller_passed_pick_the_api_without_listing_models() -> None:
    client, listing, apis = _multi_format_client()
    details = ModelInfo.from_listing("claude-haiku-5-5", "openai_chat", {})

    await client.chat(model="claude-haiku-5-5", messages=[], model_info=details)

    assert apis["openai_chat"].chat_calls[0]["model_info"] is details
    assert listing.list_calls == 0


async def test_listed_details_are_passed_to_the_api() -> None:
    client, listing, apis = _multi_format_client()

    await client.chat(model="gpt-5.4", messages=[])

    details = apis["openai_responses"].chat_calls[0]["model_info"]
    assert details.name == "gpt-5.4"
    assert details.request_format == "openai_responses"


async def test_unlisted_model_on_a_multi_format_provider_has_actionable_error() -> None:
    client, _, _ = _multi_format_client()

    with pytest.raises(ProviderError, match="Refresh the model list"):
        await client.chat(model="removed-model", messages=[])


async def test_model_in_a_format_the_provider_does_not_serve_has_actionable_error() -> None:
    api = _RecordingApi()
    client = ProviderClient(api, {"ollama": api})

    with pytest.raises(ProviderError, match="Refresh the model list"):
        await client.chat(
            model="gpt-5.4",
            messages=[],
            model_info=ModelInfo.from_listing("gpt-5.4", "openai_responses", {}),
        )


async def test_single_format_provider_uses_its_format_for_an_unlisted_model() -> None:
    api = _RecordingApi()
    client = ProviderClient(api, {"openai_chat": api})

    await client.chat(model="local-model", messages=[])

    details = api.chat_calls[0]["model_info"]
    assert details.name == "local-model"
    assert details.request_format == "openai_chat"
    assert api.list_calls == 0


async def test_find_model_returns_the_listed_details() -> None:
    client, listing, _ = _multi_format_client()

    details = await client.find_model("gpt-5.4")

    assert details is listing.models[1]


async def test_find_model_returns_none_for_an_unlisted_model() -> None:
    client, _, _ = _multi_format_client()

    assert await client.find_model("removed-model") is None


async def test_find_model_returns_none_when_listing_fails() -> None:
    api = _RecordingApi(error=ProviderError("Could not reach the provider", retryable=True))
    client = ProviderClient(api, {"openai_chat": api})

    assert await client.find_model("gpt-5.4") is None


async def test_failed_listing_on_a_multi_format_provider_reports_the_listing_error() -> None:
    listing = _RecordingApi(error=ProviderError("Could not reach Aperture"))
    api = _RecordingApi()
    client = ProviderClient(listing, {"anthropic_messages": api, "openai_responses": api})

    with pytest.raises(ProviderError, match="Could not reach Aperture"):
        await client.chat(model="gpt-5.4", messages=[])


def test_invalidating_clears_the_listing_and_every_api_once() -> None:
    single = _RecordingApi()
    ProviderClient(single, {"ollama": single}).invalidate_model_cache()
    client, listing, apis = _multi_format_client()

    client.invalidate_model_cache()

    assert single.invalidations == 1
    assert listing.invalidations == 1
    assert all(api.invalidations == 1 for api in apis.values())


@pytest.mark.parametrize(("details", "think", "options", "sent"), [
    (
        ModelInfo.from_listing("claude-haiku-4-5-20251001", "anthropic_messages", {}),
        False,
        {"temperature": 0.2, "top_p": 0.9, "top_k": 20, "num_predict": 4096},
        {"num_predict": 4096},
    ),
    (
        ModelInfo(name="m", request_format="ollama", inference_controls=["context_window"]),
        False,
        {"temperature": 0, "num_ctx": 8192, "top_p": None},
        {"num_ctx": 8192},
    ),
    (
        ModelInfo(
            name="m", request_format="anthropic_messages",
            supports_thinking=True,
            inference_controls=["temperature", "top_k", "top_p", "num_predict", "think"],
            thinking_excluded_controls=["temperature", "top_k", "top_p"],
        ),
        True,
        {"temperature": 0.3, "top_k": 20, "top_p": 0.9, "num_predict": 512},
        {"num_predict": 512},
    ),
])
async def test_the_api_gets_only_the_options_the_model_accepts(
    details: ModelInfo, think: bool, options: dict[str, Any], sent: dict[str, Any],
) -> None:
    api = _RecordingApi()
    client = ProviderClient(api, {details.request_format: api})

    await client.chat(model=details.name, messages=[], options=options, think=think, model_info=details)

    assert api.chat_calls[0]["options"] == sent
