"""Tests for the OpenAI-compatible provider adapter: message conversion, normalization, and caching."""

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from llm import ModelInfo, ProviderError, provider_adapter

OpenAIProvider = provider_adapter("openai_compat")


# ---------------------------------------------------------------------------
# Fake response objects (no openai dep needed)
# ---------------------------------------------------------------------------


@dataclass
class _FakeFunction:
    name: str
    arguments: str  # JSON string, as OpenAI sends it


@dataclass
class _FakeToolCall:
    id: str
    function: _FakeFunction


@dataclass
class _FakeMessage:
    content: str | None = None
    tool_calls: list[_FakeToolCall] | None = None


@dataclass
class _FakeChoice:
    message: _FakeMessage
    finish_reason: str | None = None


@dataclass
class _FakeUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class _FakeResponse:
    choices: list[_FakeChoice]
    usage: _FakeUsage = field(default_factory=_FakeUsage)


def _client() -> MagicMock:
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=_FakeResponse(choices=[_FakeChoice(message=_FakeMessage(content="ok"))]),
    )
    client.models.list = AsyncMock()
    return client


async def _convert_messages_for_openai(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    client = _client()
    await OpenAIProvider(client=client).chat(model="m", messages=messages)
    return client.chat.completions.create.call_args.kwargs["messages"]


async def _normalize_response(raw: Any):
    client = _client()
    client.chat.completions.create.return_value = raw
    return await OpenAIProvider(client=client).chat(model="m", messages=[{"role": "user", "content": "hi"}])


async def _async_iter(items):
    for item in items:
        yield item


def _tool_call_chunk(index: int, tool_call: dict[str, str]) -> SimpleNamespace:
    delta = SimpleNamespace(
        content=None,
        tool_calls=[SimpleNamespace(
            index=index, id=tool_call["id"],
            function=SimpleNamespace(name=tool_call["name"], arguments=tool_call["arguments"]),
        )],
    )
    return SimpleNamespace(usage=None, choices=[SimpleNamespace(finish_reason=None, delta=delta)])


async def _build_tool_calls(tc_accum: dict[int, dict[str, str]]):
    client = _client()
    client.chat.completions.create.return_value = _async_iter(
        [_tool_call_chunk(index, tool_call) for index, tool_call in tc_accum.items()]
    )
    chunks = [chunk async for chunk in OpenAIProvider(client=client).chat_stream(model="m", messages=[])]
    return chunks[-1].message.tool_calls


async def _wrap_error(exc: Exception) -> ProviderError:
    client = _client()
    client.chat.completions.create.side_effect = exc
    with pytest.raises(ProviderError) as caught:
        await OpenAIProvider(client=client).chat(model="m", messages=[{"role": "user", "content": "hi"}])
    return caught.value


# ---------------------------------------------------------------------------
# _convert_messages_for_openai
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestConvertMessagesForOpenAI:
    @pytest.mark.asyncio
    async def test_user_message_passes_through(self):
        """User messages are returned unchanged."""
        msgs = [{"role": "user", "content": "hello"}]
        result = await _convert_messages_for_openai(msgs)
        assert result == msgs

    @pytest.mark.asyncio
    async def test_assistant_message_without_tool_calls_passes_through(self):
        """Plain assistant messages need no conversion."""
        msgs = [{"role": "assistant", "content": "hi"}]
        result = await _convert_messages_for_openai(msgs)
        assert result == msgs

    @pytest.mark.asyncio
    async def test_tool_call_arguments_serialized_to_json_string(self):
        """dict arguments must become a JSON string for OpenAI."""
        msgs = [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "function": {"name": "search", "arguments": {"query": "test"}},
                    }
                ],
            }
        ]
        result = await _convert_messages_for_openai(msgs)
        tc = result[0]["tool_calls"][0]
        assert tc["type"] == "function"
        assert tc["id"] == "call_1"
        assert isinstance(tc["function"]["arguments"], str)
        assert json.loads(tc["function"]["arguments"]) == {"query": "test"}

    @pytest.mark.asyncio
    async def test_tool_call_arguments_already_string_preserved(self):
        """If arguments are already a string, they pass through as-is."""
        msgs = [
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_2",
                        "function": {"name": "fn", "arguments": '{"k": "v"}'},
                    }
                ],
            }
        ]
        result = await _convert_messages_for_openai(msgs)
        assert result[0]["tool_calls"][0]["function"]["arguments"] == '{"k": "v"}'

    @pytest.mark.asyncio
    async def test_multiple_tool_calls(self):
        """Multiple tool calls in one message are all converted."""
        msgs = [
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "a", "function": {"name": "f1", "arguments": {"x": 1}}},
                    {"id": "b", "function": {"name": "f2", "arguments": {"y": 2}}},
                ],
            }
        ]
        result = await _convert_messages_for_openai(msgs)
        args0 = json.loads(result[0]["tool_calls"][0]["function"]["arguments"])
        args1 = json.loads(result[0]["tool_calls"][1]["function"]["arguments"])
        assert args0 == {"x": 1}
        assert args1 == {"y": 2}


# ---------------------------------------------------------------------------
# _build_tool_calls
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestBuildToolCalls:
    @pytest.mark.asyncio
    async def test_valid_json_arguments(self):
        """Accumulated JSON string is parsed into a dict."""
        accum = {0: {"id": "call_1", "name": "search", "arguments": '{"q": "hello"}'}}
        result = await _build_tool_calls(accum)
        assert result is not None
        assert len(result) == 1
        assert result[0].id == "call_1"
        assert result[0].function.name == "search"
        assert result[0].function.arguments == {"q": "hello"}

    @pytest.mark.asyncio
    async def test_invalid_json_arguments_becomes_empty_dict(self):
        """If arguments can't be parsed, fall back to empty dict."""
        accum = {0: {"id": "x", "name": "fn", "arguments": "not-json{"}}
        result = await _build_tool_calls(accum)
        assert result is not None
        assert result[0].function.arguments == {}

    @pytest.mark.asyncio
    async def test_empty_accum_returns_none(self):
        """Empty accumulator produces None (no tool calls)."""
        result = await _build_tool_calls({})
        assert result is None

    @pytest.mark.asyncio
    async def test_multiple_tool_calls_ordered_by_index(self):
        """Tool calls are produced in index order."""
        accum = {
            0: {"id": "first", "name": "f1", "arguments": "{}"},
            1: {"id": "second", "name": "f2", "arguments": "{}"},
        }
        result = await _build_tool_calls(accum)
        assert result is not None
        assert result[0].id == "first"
        assert result[1].id == "second"


# ---------------------------------------------------------------------------
# _normalize_response
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestNormalizeResponse:
    @pytest.mark.asyncio
    async def test_content_only(self):
        raw = _FakeResponse(
            choices=[_FakeChoice(message=_FakeMessage(content="hello"), finish_reason="stop")],
            usage=_FakeUsage(prompt_tokens=10, completion_tokens=5),
        )
        result = await _normalize_response(raw)
        assert result.message.content == "hello"
        assert result.message.tool_calls is None
        assert result.usage.prompt_tokens == 10
        assert result.usage.completion_tokens == 5
        assert result.done_reason == "stop"
        assert result.raw is raw

    @pytest.mark.asyncio
    async def test_tool_calls(self):
        tc = _FakeToolCall(
            id="call_1",
            function=_FakeFunction(name="search", arguments='{"q": "test"}'),
        )
        raw = _FakeResponse(
            choices=[_FakeChoice(message=_FakeMessage(tool_calls=[tc]), finish_reason="tool_calls")],
        )
        result = await _normalize_response(raw)
        assert result.message.tool_calls is not None
        assert len(result.message.tool_calls) == 1
        assert result.message.tool_calls[0].id == "call_1"
        assert result.message.tool_calls[0].function.name == "search"
        assert result.message.tool_calls[0].function.arguments == {"q": "test"}
        assert result.done_reason == "tool_calls"

    @pytest.mark.asyncio
    async def test_invalid_tool_call_arguments_become_empty(self):
        tc = _FakeToolCall(id="x", function=_FakeFunction(name="fn", arguments="bad{"))
        raw = _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(tool_calls=[tc]))])
        result = await _normalize_response(raw)
        assert result.message.tool_calls[0].function.arguments == {}

    @pytest.mark.asyncio
    async def test_finish_reason_mapped(self):
        raw = _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(content="hi"), finish_reason="length")])
        result = await _normalize_response(raw)
        assert result.done_reason == "length"

    @pytest.mark.asyncio
    async def test_no_usage(self):
        raw = _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(content="hi"))], usage=None)
        result = await _normalize_response(raw)
        assert result.usage.prompt_tokens == 0
        assert result.usage.completion_tokens == 0


# ---------------------------------------------------------------------------
# _wrap_error
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestWrapError:
    @pytest.mark.asyncio
    async def test_generic_exception_not_retryable(self):
        exc = RuntimeError("something failed")
        result = await _wrap_error(exc)
        assert isinstance(result, ProviderError)
        assert result.retryable is False
        assert result.status_code is None
        assert result.__cause__ is exc


# ---------------------------------------------------------------------------
# OpenAIProvider — model cache
# ---------------------------------------------------------------------------


def _model(model_id: str) -> MagicMock:
    model = MagicMock()
    model.id = model_id
    return model


@pytest.mark.unit
class TestOpenAIProviderModelCache:
    @pytest.mark.asyncio
    async def test_first_call_fetches_from_client(self):
        client = _client()
        client.models.list.return_value = MagicMock(data=[_model("gpt-4"), _model("gpt-3.5-turbo")])

        result = await OpenAIProvider(client=client).list_models()

        assert [m.name for m in result] == ["gpt-4", "gpt-3.5-turbo"]
        assert all(isinstance(m, ModelInfo) for m in result)

    @pytest.mark.asyncio
    async def test_cache_hit_skips_client(self):
        """A fresh cached result is returned without calling the client again."""
        client = _client()
        client.models.list.return_value = MagicMock(data=[_model("gpt-4")])
        provider = OpenAIProvider(client=client)

        await provider.list_models()
        result = await provider.list_models()

        assert [m.name for m in result] == ["gpt-4"]
        client.models.list.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_invalidate_then_fetch(self):
        """After invalidation, next list_models call fetches fresh data."""
        client = _client()
        client.models.list.return_value = MagicMock(data=[_model("old-model")])
        provider = OpenAIProvider(client=client)
        await provider.list_models()

        provider.invalidate_model_cache()
        client.models.list.return_value = MagicMock(data=[_model("new-model")])

        result = await provider.list_models()
        assert [m.name for m in result] == ["new-model"]
        assert client.models.list.await_count == 2
