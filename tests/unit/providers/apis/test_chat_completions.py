"""Tests for Chat Completions message conversion, normalization, and caching."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
import pytest
from openai.types import Model

from providers import ModelInfo, ProviderClient, ProviderError

from tests.provider_clients import client_for

pytestmark = pytest.mark.unit


@dataclass
class _FakeFunction:
    name: str
    arguments: str


@dataclass
class _FakeToolCall:
    id: str
    function: _FakeFunction
    type: str = "function"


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


def _provider(tmp_path: Path, client: MagicMock) -> ProviderClient:
    with patch("openai.AsyncOpenAI", return_value=client):
        return client_for(tmp_path, "openai_compat")


async def _convert_messages_for_openai(tmp_path: Path, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    client = _client()
    await _provider(tmp_path, client).chat(model="m", messages=messages)
    return client.chat.completions.create.call_args.kwargs["messages"]


async def _normalize_response(tmp_path: Path, raw: Any):
    client = _client()
    client.chat.completions.create.return_value = raw
    return await _provider(tmp_path, client).chat(model="m", messages=[{"role": "user", "content": "hi"}])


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


async def _build_tool_calls(tmp_path: Path, tc_accum: dict[int, dict[str, str]]):
    client = _client()
    client.chat.completions.create.return_value = _async_iter(
        [_tool_call_chunk(index, tool_call) for index, tool_call in tc_accum.items()]
    )
    chunks = [chunk async for chunk in _provider(tmp_path, client).chat_stream(model="m", messages=[])]
    return chunks[-1].message.tool_calls


async def _wrap_error(tmp_path: Path, exc: Exception) -> ProviderError:
    client = _client()
    client.chat.completions.create.side_effect = exc
    with pytest.raises(ProviderError) as caught:
        await _provider(tmp_path, client).chat(model="m", messages=[{"role": "user", "content": "hi"}])
    return caught.value


@pytest.mark.asyncio
async def test_convert_user_message_passes_through(tmp_path: Path):
    """User messages are returned unchanged."""
    msgs = [{"role": "user", "content": "hello"}]
    result = await _convert_messages_for_openai(tmp_path, msgs)
    assert result == msgs


@pytest.mark.asyncio
async def test_convert_assistant_message_without_tool_calls_passes_through(tmp_path: Path):
    """Plain assistant messages need no conversion."""
    msgs = [{"role": "assistant", "content": "hi"}]
    result = await _convert_messages_for_openai(tmp_path, msgs)
    assert result == msgs


@pytest.mark.asyncio
async def test_convert_tool_call_arguments_serialized_to_json_string(tmp_path: Path):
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
    result = await _convert_messages_for_openai(tmp_path, msgs)
    tc = result[0]["tool_calls"][0]
    assert tc["type"] == "function"
    assert tc["id"] == "call_1"
    assert isinstance(tc["function"]["arguments"], str)
    assert json.loads(tc["function"]["arguments"]) == {"query": "test"}


@pytest.mark.asyncio
async def test_convert_tool_call_arguments_already_string_preserved(tmp_path: Path):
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
    result = await _convert_messages_for_openai(tmp_path, msgs)
    assert result[0]["tool_calls"][0]["function"]["arguments"] == '{"k": "v"}'


@pytest.mark.asyncio
async def test_convert_multiple_tool_calls(tmp_path: Path):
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
    result = await _convert_messages_for_openai(tmp_path, msgs)
    args0 = json.loads(result[0]["tool_calls"][0]["function"]["arguments"])
    args1 = json.loads(result[0]["tool_calls"][1]["function"]["arguments"])
    assert args0 == {"x": 1}
    assert args1 == {"y": 2}


@pytest.mark.asyncio
async def test_build_tool_calls_valid_json_arguments(tmp_path: Path):
    """Accumulated JSON string is parsed into a dict."""
    accum = {0: {"id": "call_1", "name": "search", "arguments": '{"q": "hello"}'}}
    result = await _build_tool_calls(tmp_path, accum)
    assert result is not None
    assert len(result) == 1
    assert result[0].id == "call_1"
    assert result[0].function.name == "search"
    assert result[0].function.arguments == {"q": "hello"}


@pytest.mark.asyncio
async def test_build_tool_calls_invalid_json_arguments_becomes_empty_dict(tmp_path: Path):
    """If arguments can't be parsed, fall back to empty dict."""
    accum = {0: {"id": "x", "name": "fn", "arguments": "not-json{"}}
    result = await _build_tool_calls(tmp_path, accum)
    assert result is not None
    assert result[0].function.arguments == {}


@pytest.mark.asyncio
async def test_build_tool_calls_empty_accum_returns_none(tmp_path: Path):
    """Empty accumulator produces None (no tool calls)."""
    result = await _build_tool_calls(tmp_path, {})
    assert result is None


@pytest.mark.asyncio
async def test_build_tool_calls_ordered_by_index(tmp_path: Path):
    """Tool calls are produced in index order."""
    accum = {
        0: {"id": "first", "name": "f1", "arguments": "{}"},
        1: {"id": "second", "name": "f2", "arguments": "{}"},
    }
    result = await _build_tool_calls(tmp_path, accum)
    assert result is not None
    assert result[0].id == "first"
    assert result[1].id == "second"


@pytest.mark.asyncio
async def test_normalize_content_only(tmp_path: Path):
    raw = _FakeResponse(
        choices=[_FakeChoice(message=_FakeMessage(content="hello"), finish_reason="stop")],
        usage=_FakeUsage(prompt_tokens=10, completion_tokens=5),
    )
    result = await _normalize_response(tmp_path, raw)
    assert result.message.content == "hello"
    assert result.message.tool_calls is None
    assert result.usage.prompt_tokens == 10
    assert result.usage.completion_tokens == 5
    assert result.done_reason == "stop"
    assert result.raw is raw


@pytest.mark.asyncio
async def test_normalize_tool_calls(tmp_path: Path):
    tc = _FakeToolCall(
        id="call_1",
        function=_FakeFunction(name="search", arguments='{"q": "test"}'),
    )
    raw = _FakeResponse(
        choices=[_FakeChoice(message=_FakeMessage(tool_calls=[tc]), finish_reason="tool_calls")],
    )
    result = await _normalize_response(tmp_path, raw)
    assert result.message.tool_calls is not None
    assert len(result.message.tool_calls) == 1
    assert result.message.tool_calls[0].id == "call_1"
    assert result.message.tool_calls[0].function.name == "search"
    assert result.message.tool_calls[0].function.arguments == {"q": "test"}
    assert result.done_reason == "tool_calls"


@pytest.mark.asyncio
async def test_normalize_invalid_tool_call_arguments_become_empty(tmp_path: Path):
    tc = _FakeToolCall(id="x", function=_FakeFunction(name="fn", arguments="bad{"))
    raw = _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(tool_calls=[tc]))])
    result = await _normalize_response(tmp_path, raw)
    assert result.message.tool_calls[0].function.arguments == {}


@pytest.mark.asyncio
async def test_normalize_finish_reason_mapped(tmp_path: Path):
    raw = _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(content="hi"), finish_reason="length")])
    result = await _normalize_response(tmp_path, raw)
    assert result.done_reason == "length"


@pytest.mark.asyncio
async def test_normalize_no_usage(tmp_path: Path):
    raw = _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(content="hi"))], usage=None)
    result = await _normalize_response(tmp_path, raw)
    assert result.usage.prompt_tokens == 0
    assert result.usage.completion_tokens == 0


@pytest.mark.asyncio
async def test_wrap_generic_exception_not_retryable(tmp_path: Path):
    exc = RuntimeError("something failed")
    result = await _wrap_error(tmp_path, exc)
    assert isinstance(result, ProviderError)
    assert result.retryable is False
    assert result.status_code is None
    assert result.__cause__ is exc


def _model(model_id: str) -> MagicMock:
    model = MagicMock()
    model.id = model_id
    return model


@pytest.mark.asyncio
async def test_model_cache_first_call_fetches_from_client(tmp_path: Path):
    client = _client()
    client.models.list.return_value = MagicMock(data=[_model("gpt-4"), _model("gpt-3.5-turbo")])

    result = await _provider(tmp_path, client).list_models()

    assert [m.name for m in result] == ["gpt-4", "gpt-3.5-turbo"]
    assert all(isinstance(m, ModelInfo) for m in result)


@pytest.mark.asyncio
async def test_model_cache_hit_skips_client(tmp_path: Path):
    """A fresh cached result is returned without calling the client again."""
    client = _client()
    client.models.list.return_value = MagicMock(data=[_model("gpt-4")])
    provider = _provider(tmp_path, client)

    await provider.list_models()
    result = await provider.list_models()

    assert [m.name for m in result] == ["gpt-4"]
    client.models.list.assert_awaited_once()


@pytest.mark.asyncio
async def test_model_cache_invalidate_then_fetch(tmp_path: Path):
    """After invalidation, next list_models call fetches fresh data."""
    client = _client()
    client.models.list.return_value = MagicMock(data=[_model("old-model")])
    provider = _provider(tmp_path, client)
    await provider.list_models()

    provider.invalidate_model_cache()
    client.models.list.return_value = MagicMock(data=[_model("new-model")])

    result = await provider.list_models()
    assert [m.name for m in result] == ["new-model"]
    assert client.models.list.await_count == 2


@pytest.mark.asyncio
async def test_sampling_follows_the_provider_parameter_list(tmp_path: Path) -> None:
    messages = [{"role": "user", "content": "hi"}]
    listed_client = _client()
    unlisted_client = _client()
    listed_info = ModelInfo.from_listing("openai/gpt-5.4", "openai_chat", {
        "supported_parameters": ["temperature", "max_tokens"],
    })

    await _provider(tmp_path, listed_client).chat(
        model="openai/gpt-5.4", messages=messages, options={"temperature": 0.3}, model_info=listed_info,
    )
    await _provider(tmp_path, unlisted_client).chat(
        model="gpt-5.4", messages=messages, options={"temperature": 0.3},
        model_info=ModelInfo.from_listing("gpt-5.4", "openai_chat", {}),
    )

    assert listed_client.chat.completions.create.call_args.kwargs["temperature"] == 0.3
    assert "temperature" not in unlisted_client.chat.completions.create.call_args.kwargs


def _openrouter_model(model_id: str, supported_parameters: list[str]) -> SimpleNamespace:
    return SimpleNamespace(id=model_id, supported_parameters=supported_parameters)


@pytest.mark.asyncio
async def test_listed_top_k_and_repetition_penalty_become_controls(tmp_path: Path) -> None:
    client = _client()
    client.models.list.return_value = MagicMock(data=[
        _openrouter_model("meta-llama/llama-3.3-70b-instruct", [
            "temperature", "top_p", "top_k", "repetition_penalty", "max_tokens",
        ]),
        _openrouter_model("openai/gpt-4o", ["temperature", "top_p", "max_tokens"]),
    ])

    listed, unlisted = await _provider(tmp_path, client).list_models()

    assert {"top_k", "repeat_penalty"} <= set(listed.inference_controls or [])
    assert not {"top_k", "repeat_penalty"} & set(unlisted.inference_controls or [])


@pytest.mark.asyncio
async def test_vllm_max_model_len_is_the_context_size(tmp_path: Path) -> None:
    client = _client()
    client.models.list.return_value = MagicMock(data=[Model.model_validate({
        "id": "Qwen/Qwen3-8B", "object": "model", "created": 0, "owned_by": "vllm", "max_model_len": 32_768,
    })])

    [model] = await _provider(tmp_path, client).list_models()

    assert model.context_window == 32_768
    assert "context_window" not in (model.inference_controls or [])


def test_chat_models_without_a_parameter_list_omit_top_k_and_repeat_penalty() -> None:
    controls = ModelInfo.from_listing("gpt-4o", "openai_chat", {}).inference_controls or []

    assert "top_k" not in controls
    assert "repeat_penalty" not in controls


@pytest.mark.asyncio
async def test_listed_top_k_and_repetition_penalty_reach_the_request_body(tmp_path: Path) -> None:
    messages = [{"role": "user", "content": "hi"}]
    options = {"temperature": 0.3, "top_k": 40, "repeat_penalty": 1.1}
    listed_client = _client()
    unlisted_client = _client()
    listed_info = ModelInfo.from_listing("meta-llama/llama-3.3-70b-instruct", "openai_chat", {
        "supported_parameters": ["temperature", "top_k", "repetition_penalty"],
    })

    await _provider(tmp_path, listed_client).chat(
        model=listed_info.name, messages=messages, options=options, model_info=listed_info,
    )
    await _provider(tmp_path, unlisted_client).chat(
        model="gpt-4o", messages=messages, options=options,
        model_info=ModelInfo.from_listing("gpt-4o", "openai_chat", {}),
    )

    listed_kwargs = listed_client.chat.completions.create.call_args.kwargs
    unlisted_kwargs = unlisted_client.chat.completions.create.call_args.kwargs
    assert listed_kwargs["extra_body"] == {"top_k": 40, "repetition_penalty": 1.1}
    assert listed_kwargs["temperature"] == 0.3
    assert "top_k" not in listed_kwargs
    assert "extra_body" not in unlisted_kwargs
    assert unlisted_kwargs["temperature"] == 0.3


async def _empty_thinking_request(tmp_path: Path, model: str, think: bool) -> dict[str, Any]:
    client = _client()
    await _provider(tmp_path, client).chat(
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        options={},
        think=think,
        model_info=ModelInfo.from_listing(model, "openai_chat", {}),
    )
    return client.chat.completions.create.call_args.kwargs


@pytest.mark.asyncio
@pytest.mark.parametrize("think", [False, True])
async def test_empty_thinking_sends_the_known_default_effort(tmp_path: Path, think: bool):
    kwargs = await _empty_thinking_request(tmp_path, "us.moonshotai.kimi-k3", think=think)

    assert kwargs["reasoning_effort"] == "max"


@pytest.mark.asyncio
@pytest.mark.parametrize("think", [False, True])
async def test_empty_thinking_on_an_automatic_model_sends_no_effort(tmp_path: Path, think: bool):
    kwargs = await _empty_thinking_request(tmp_path, "gpt-5.6", think=think)

    assert "reasoning_effort" not in kwargs


@pytest.mark.asyncio
async def test_a_chosen_level_wins_over_the_default(tmp_path: Path):
    client = _client()
    await _provider(tmp_path, client).chat(
        model="us.moonshotai.kimi-k3",
        messages=[{"role": "user", "content": "hi"}],
        options={"reasoning_effort": "low"},
        think=True,
        model_info=ModelInfo.from_listing("us.moonshotai.kimi-k3", "openai_chat", {}),
    )

    assert client.chat.completions.create.call_args.kwargs["reasoning_effort"] == "low"


_UNSUPPORTED_MAX_TOKENS = {
    "error": {
        "message": "Unsupported parameter: 'max_tokens' is not supported with this model. "
        "Use 'max_completion_tokens' instead.",
        "type": "invalid_request_error",
        "param": "max_tokens",
        "code": "unsupported_parameter",
    }
}

_OUTPUT_LIMIT_REACHED = {
    "error": {
        "message": "Could not finish the message because max_tokens or model output limit was reached. "
        "Please try again with higher max_tokens.",
        "type": "invalid_request_error",
        "param": None,
        "code": None,
    }
}

_COMPLETION = {
    "id": "c",
    "object": "chat.completion",
    "created": 1,
    "model": "gpt-5-nano",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}],
}

_CHUNK = {
    "id": "c",
    "object": "chat.completion.chunk",
    "created": 1,
    "model": "gpt-5-nano",
    "choices": [{"index": 0, "delta": {"content": "hi"}, "finish_reason": "stop"}],
}

_Send = Callable[..., Awaitable[httpx2.Response]]


def _openai_server(max_tokens_error: dict[str, object] | None) -> tuple[list[dict[str, object]], _Send]:
    bodies: list[dict[str, object]] = []

    async def send(client: httpx2.AsyncClient, request: httpx2.Request, **kwargs: object) -> httpx2.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if max_tokens_error is not None and "max_tokens" in body:
            return httpx2.Response(400, json=max_tokens_error, request=request)
        if body.get("stream"):
            events = f"data: {json.dumps(_CHUNK)}\n\ndata: [DONE]\n\n"
            return httpx2.Response(
                200, content=events.encode(), headers={"content-type": "text/event-stream"}, request=request,
            )
        return httpx2.Response(200, json=_COMPLETION, request=request)

    return bodies, send


async def _chat(client: ProviderClient, send: _Send) -> str | None:
    with patch.object(httpx2.AsyncClient, "send", send):
        response = await client.chat(
            model="gpt-5-nano",
            messages=[{"role": "user", "content": "hi"}],
            options={"num_predict": 50},
            model_info=ModelInfo.from_listing("gpt-5-nano", "openai_chat", {}),
        )
    return response.message.content


@pytest.mark.asyncio
async def test_output_limit_is_sent_as_max_tokens(tmp_path: Path):
    bodies, send = _openai_server(max_tokens_error=None)

    assert await _chat(client_for(tmp_path, "openai_compat"), send) == "hi"

    [body] = bodies
    assert body["max_tokens"] == 50
    assert "max_completion_tokens" not in body


@pytest.mark.asyncio
async def test_rejected_max_tokens_is_resent_as_max_completion_tokens(tmp_path: Path):
    bodies, send = _openai_server(max_tokens_error=_UNSUPPORTED_MAX_TOKENS)

    assert await _chat(client_for(tmp_path, "openai_compat"), send) == "hi"

    first, second = bodies
    assert first["max_tokens"] == 50
    assert second["max_completion_tokens"] == 50
    assert "max_tokens" not in second


@pytest.mark.asyncio
async def test_a_model_that_rejected_max_tokens_gets_max_completion_tokens_first_next_time(tmp_path: Path):
    bodies, send = _openai_server(max_tokens_error=_UNSUPPORTED_MAX_TOKENS)
    client = client_for(tmp_path, "openai_compat")

    await _chat(client, send)
    await _chat(client, send)

    assert len(bodies) == 3
    assert bodies[2]["max_completion_tokens"] == 50
    assert "max_tokens" not in bodies[2]


@pytest.mark.asyncio
async def test_rejected_max_tokens_is_resent_when_streaming(tmp_path: Path):
    bodies, send = _openai_server(max_tokens_error=_UNSUPPORTED_MAX_TOKENS)
    client = client_for(tmp_path, "openai_compat")

    with patch.object(httpx2.AsyncClient, "send", send):
        chunks = [
            chunk
            async for chunk in client.chat_stream(
                model="gpt-5-nano",
                messages=[{"role": "user", "content": "hi"}],
                options={"num_predict": 50},
                model_info=ModelInfo.from_listing("gpt-5-nano", "openai_chat", {}),
            )
        ]

    assert chunks[-1].message.content == "hi"
    first, second = bodies
    assert first["max_tokens"] == 50
    assert second["max_completion_tokens"] == 50
    assert "max_tokens" not in second


@pytest.mark.asyncio
async def test_other_bad_requests_are_not_resent(tmp_path: Path):
    bodies, send = _openai_server(max_tokens_error=_OUTPUT_LIMIT_REACHED)

    with pytest.raises(ProviderError) as caught:
        await _chat(client_for(tmp_path, "openai_compat"), send)

    assert caught.value.status_code == 400
    assert len(bodies) == 1


@pytest.mark.asyncio
async def test_listed_prices_become_dollars_per_million_tokens(tmp_path: Path) -> None:
    client = _client()
    client.models.list.return_value = MagicMock(data=[
        Model.model_validate({
            "id": "anthropic/claude-haiku-4.5", "object": "model", "created": 0, "owned_by": "openrouter",
            "pricing": {"prompt": "0.000001", "completion": "0.000005"},
        }),
        Model.model_validate({
            "id": "meta/muse-ember-1.1:free", "object": "model", "created": 0, "owned_by": "openrouter",
            "pricing": {"prompt": "0", "completion": "0"},
        }),
        Model.model_validate({
            "id": "openrouter/auto", "object": "model", "created": 0, "owned_by": "openrouter",
            "pricing": {"prompt": "-1", "completion": "-1"},
        }),
        Model.model_validate({"id": "local-model", "object": "model", "created": 0, "owned_by": "vllm"}),
    ])

    priced, free, routed, unpriced = await _provider(tmp_path, client).list_models()

    assert (priced.input_price, priced.output_price) == (1.0, 5.0)
    assert (free.input_price, free.output_price) == (0.0, 0.0)
    assert (routed.input_price, routed.output_price) == (None, None)
    assert (unpriced.input_price, unpriced.output_price) == (None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(("chosen", "sent"), [(999_999, 128_000), (-1, None)])
async def test_streamed_request_sends_max_output_up_to_the_model_maximum(
    tmp_path: Path, chosen: int, sent: int | None,
):
    bodies, send = _openai_server(max_tokens_error=None)
    client = client_for(tmp_path, "openai_compat")

    with patch.object(httpx2.AsyncClient, "send", send):
        async for _ in client.chat_stream(
            model="gpt-5-nano",
            messages=[{"role": "user", "content": "hi"}],
            options={"num_predict": chosen},
            model_info=ModelInfo.from_listing("gpt-5-nano", "openai_chat", {}),
        ):
            pass

    [body] = bodies
    assert body.get("max_tokens") == sent
