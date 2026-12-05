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
    build_model_info,
)


class _RecordingApi:
    def __init__(self, models: list[ModelInfo] | None = None) -> None:
        self.models = models or []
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
        return self.models

    def invalidate_model_cache(self) -> None:
        self.invalidations += 1


def _multi_format_client() -> tuple[ProviderClient, dict[RequestFormat, _RecordingApi]]:
    listing = _RecordingApi([
        build_model_info("claude-haiku-5-5", "anthropic_messages", {}),
        build_model_info("gpt-5.4", "openai_responses", {}),
    ])
    apis: dict[RequestFormat, _RecordingApi] = {
        "anthropic_messages": _RecordingApi(),
        "openai_responses": _RecordingApi(),
        "openai_chat": _RecordingApi(),
    }
    return ProviderClient(listing, apis), apis


@pytest.mark.unit
async def test_each_model_goes_to_the_api_for_its_request_format() -> None:
    client, apis = _multi_format_client()

    await client.chat(model="claude-haiku-5-5", messages=[], think=True)
    events = [event async for event in client.chat_stream(model="gpt-5.4", messages=[])]

    assert apis["anthropic_messages"].chat_calls[0]["model"] == "claude-haiku-5-5"
    assert apis["anthropic_messages"].chat_calls[0]["think"] is True
    assert apis["openai_responses"].chat_calls[0]["model"] == "gpt-5.4"
    assert apis["openai_chat"].chat_calls == []
    assert isinstance(events[0], ChatDelta)


@pytest.mark.unit
async def test_details_the_caller_passed_pick_the_api_without_listing_models() -> None:
    client, apis = _multi_format_client()
    details = build_model_info("claude-haiku-5-5", "openai_chat", {})

    await client.chat(model="claude-haiku-5-5", messages=[], model_info=details)

    assert apis["openai_chat"].chat_calls[0]["model_info"] is details
    assert client._models.list_calls == 0  # type: ignore[attr-defined]


@pytest.mark.unit
async def test_listed_details_are_passed_to_the_api() -> None:
    client, apis = _multi_format_client()

    await client.chat(model="gpt-5.4", messages=[])

    details = apis["openai_responses"].chat_calls[0]["model_info"]
    assert details.name == "gpt-5.4"
    assert details.request_format == "openai_responses"


@pytest.mark.unit
async def test_unlisted_model_on_a_multi_format_provider_has_actionable_error() -> None:
    client, _ = _multi_format_client()

    with pytest.raises(ProviderError, match="Refresh the model list"):
        await client.chat(model="removed-model", messages=[])


@pytest.mark.unit
async def test_model_in_a_format_the_provider_does_not_serve_has_actionable_error() -> None:
    api = _RecordingApi()
    client = ProviderClient(api, {"ollama": api})

    with pytest.raises(ProviderError, match="Refresh the model list"):
        await client.chat(
            model="gpt-5.4",
            messages=[],
            model_info=build_model_info("gpt-5.4", "openai_responses", {}),
        )


@pytest.mark.unit
async def test_single_format_provider_uses_its_format_for_an_unlisted_model() -> None:
    api = _RecordingApi()
    client = ProviderClient(api, {"openai_chat": api})

    await client.chat(model="local-model", messages=[])

    details = api.chat_calls[0]["model_info"]
    assert details.name == "local-model"
    assert details.request_format == "openai_chat"
    assert api.list_calls == 0


@pytest.mark.unit
def test_invalidating_clears_the_listing_and_every_api_once() -> None:
    single = _RecordingApi()
    ProviderClient(single, {"ollama": single}).invalidate_model_cache()
    client, apis = _multi_format_client()

    client.invalidate_model_cache()

    assert single.invalidations == 1
    assert client._models.invalidations == 1  # type: ignore[attr-defined]
    assert all(api.invalidations == 1 for api in apis.values())
