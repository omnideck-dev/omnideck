"""Tests for Responses streaming, message conversion, and normalization."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from providers import ChatResponse, ModelInfo, ProviderClient

from tests.provider_clients import client_for

pytestmark = pytest.mark.unit


@dataclass
class _FakeItem:
    type: str
    id: str = ""
    call_id: str = ""
    name: str = ""


@dataclass
class _FakeEvent:
    type: str
    delta: str = ""
    output_index: int = 0
    item: _FakeItem | None = None
    response: Any = None


@dataclass
class _FakeContentBlock:
    type: str
    text: str = ""


@dataclass
class _FakeOutputItem:
    type: str
    content: list[_FakeContentBlock] = field(default_factory=list)
    name: str = ""
    call_id: str = ""
    arguments: str = ""


@dataclass
class _FakeSummary:
    type: str
    text: str = ""


@dataclass
class _FakeReasoning:
    type: str = "reasoning"
    summary: list[_FakeSummary] = field(default_factory=list)


@dataclass
class _FakeUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    input_tokens_details: Any = None


@dataclass
class _FakeResponse:
    output: list[_FakeOutputItem] = field(default_factory=list)
    status: str = "completed"
    usage: _FakeUsage = field(default_factory=_FakeUsage)


def _client(response: Any = None) -> AsyncMock:
    client = AsyncMock()
    client.responses.create.return_value = response if response is not None else _FakeResponse()
    return client


def _provider(tmp_path: Path, client: AsyncMock) -> ProviderClient:
    with patch("openai.AsyncOpenAI", return_value=client):
        return client_for(tmp_path, "openai")


async def _convert_messages(tmp_path: Path, messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    client = _client()
    await _provider(tmp_path, client).chat(model="m", messages=messages)
    kwargs = client.responses.create.call_args.kwargs
    return kwargs.get("instructions"), kwargs["input"]


async def _normalize_response(tmp_path: Path, raw: Any) -> ChatResponse:
    return await _provider(tmp_path, _client(raw)).chat(
        model="m", messages=[{"role": "user", "content": "hi"}],
    )


async def _extract_usage(tmp_path: Path, usage: Any):
    return (await _normalize_response(tmp_path, _FakeResponse(usage=usage))).usage


async def _stream(events: list[Any]):
    for event in events:
        yield event


async def _build_tool_calls(tmp_path: Path, tc_accum: dict[int, dict[str, str]]):
    events = []
    for index, tool_call in tc_accum.items():
        item = _FakeItem(type="function_call", id=tool_call["id"], call_id=tool_call["call_id"], name=tool_call["name"])
        events.append(_FakeEvent(type="response.output_item.added", output_index=index, item=item))
        events.append(_FakeEvent(type="response.function_call_arguments.delta", delta=tool_call["arguments"], output_index=index))
    events.append(_FakeEvent(type="response.completed", response=_FakeResponse()))
    provider = _provider(tmp_path, _client(_stream(events)))
    chunks = [chunk async for chunk in provider.chat_stream(model="m", messages=[])]
    return chunks[-1].message.tool_calls


@pytest.mark.asyncio
async def test_convert_system_becomes_instructions(tmp_path: Path):
    msgs = [{"role": "system", "content": "You are helpful."}]
    instructions, items = await _convert_messages(tmp_path, msgs)
    assert instructions == "You are helpful."
    assert items == []


@pytest.mark.asyncio
async def test_convert_user_message_passes_through(tmp_path: Path):
    msgs = [{"role": "user", "content": "hello"}]
    instructions, items = await _convert_messages(tmp_path, msgs)
    assert instructions is None
    assert items == [{"role": "user", "content": "hello"}]


@pytest.mark.asyncio
async def test_convert_user_with_images(tmp_path: Path):
    msgs = [
        {
            "role": "user",
            "content": "describe this",
            "images": [{"media_type": "image/png", "data": "abc123"}],
        }
    ]
    instructions, items = await _convert_messages(tmp_path, msgs)
    assert instructions is None
    assert items[0]["role"] == "user"
    assert isinstance(items[0]["content"], list)
    assert items[0]["content"][0] == {"type": "input_text", "text": "describe this"}
    assert items[0]["content"][1]["type"] == "input_image"


@pytest.mark.asyncio
async def test_convert_assistant_with_content(tmp_path: Path):
    msgs = [{"role": "assistant", "content": "I'll help."}]
    instructions, items = await _convert_messages(tmp_path, msgs)
    assert instructions is None
    assert items[0]["type"] == "message"
    assert items[0]["role"] == "assistant"
    assert items[0]["content"][0]["text"] == "I'll help."


@pytest.mark.asyncio
async def test_convert_assistant_with_tool_calls(tmp_path: Path):
    msgs = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call_abc",
                    "function": {"name": "search", "arguments": {"q": "test"}},
                }
            ],
        }
    ]
    instructions, items = await _convert_messages(tmp_path, msgs)
    assert instructions is None
    assert items[0]["type"] == "function_call"
    assert items[0]["call_id"] == "call_abc"
    assert items[0]["name"] == "search"
    assert json.loads(items[0]["arguments"]) == {"q": "test"}


@pytest.mark.asyncio
async def test_convert_tool_result(tmp_path: Path):
    msgs = [{"role": "tool", "tool_call_id": "call_1", "content": "result"}]
    instructions, items = await _convert_messages(tmp_path, msgs)
    assert instructions is None
    assert items[0]["type"] == "function_call_output"
    assert items[0]["call_id"] == "call_1"
    assert items[0]["output"] == "result"


@pytest.mark.asyncio
async def test_convert_tool_result_dict_content(tmp_path: Path):
    msgs = [{"role": "tool", "tool_call_id": "call_2", "content": {"k": "v"}}]
    instructions, items = await _convert_messages(tmp_path, msgs)
    assert items[0]["output"] == '{"k": "v"}'


@pytest.mark.asyncio
async def test_build_tool_calls_valid_arguments(tmp_path: Path):
    accum = {0: {"id": "fc_abc", "call_id": "call_abc", "name": "search", "arguments": '{"q": "hello"}'}}
    result = await _build_tool_calls(tmp_path, accum)
    assert result is not None
    assert len(result) == 1
    assert result[0].id == "call_abc"
    assert result[0].function.name == "search"
    assert result[0].function.arguments == {"q": "hello"}


@pytest.mark.asyncio
async def test_build_tool_calls_falls_back_to_id_when_call_id_empty(tmp_path: Path):
    accum = {0: {"id": "fc_xyz", "call_id": "", "name": "fn", "arguments": "{}"}}
    result = await _build_tool_calls(tmp_path, accum)
    assert result is not None
    assert result[0].id == "fc_xyz"


@pytest.mark.asyncio
async def test_build_tool_calls_invalid_json_arguments(tmp_path: Path):
    accum = {0: {"id": "x", "call_id": "x", "name": "fn", "arguments": "bad{"}}
    result = await _build_tool_calls(tmp_path, accum)
    assert result is not None
    assert result[0].function.arguments == {}


@pytest.mark.asyncio
async def test_build_tool_calls_empty_accum_returns_none(tmp_path: Path):
    assert await _build_tool_calls(tmp_path, {}) is None


@pytest.mark.asyncio
async def test_build_tool_calls_multiple_ordered(tmp_path: Path):
    accum = {
        0: {"id": "a", "call_id": "ca", "name": "f1", "arguments": "{}"},
        1: {"id": "b", "call_id": "cb", "name": "f2", "arguments": "{}"},
    }
    result = await _build_tool_calls(tmp_path, accum)
    assert result is not None
    assert result[0].id == "ca"
    assert result[1].id == "cb"


@pytest.mark.asyncio
async def test_normalize_content_only(tmp_path: Path):
    raw = _FakeResponse(
        output=[_FakeOutputItem(type="message", content=[_FakeContentBlock(type="output_text", text="hello")])],
        usage=_FakeUsage(input_tokens=10, output_tokens=5),
    )
    result = await _normalize_response(tmp_path, raw)
    assert result.message.content == "hello"
    assert result.message.tool_calls is None
    assert result.usage.prompt_tokens == 10
    assert result.usage.completion_tokens == 5
    assert result.done_reason == "stop"


@pytest.mark.asyncio
async def test_normalize_tool_calls(tmp_path: Path):
    raw = _FakeResponse(
        output=[
            _FakeOutputItem(
                type="function_call",
                name="search",
                call_id="call_1",
                arguments='{"q": "test"}',
            )
        ],
        status="completed",
    )
    result = await _normalize_response(tmp_path, raw)
    assert result.message.tool_calls is not None
    assert len(result.message.tool_calls) == 1
    assert result.message.tool_calls[0].id == "call_1"
    assert result.message.tool_calls[0].function.name == "search"
    assert result.message.tool_calls[0].function.arguments == {"q": "test"}
    assert result.done_reason == "tool_calls"


@pytest.mark.asyncio
async def test_normalize_reasoning_summary(tmp_path: Path):
    raw = _FakeResponse(
        output=[
            _FakeOutputItem(type="message", content=[_FakeContentBlock(type="output_text", text="answer")]),
            _FakeReasoning(type="reasoning", summary=[_FakeSummary(type="summary_text", text="thinking...")]),
        ],
    )
    result = await _normalize_response(tmp_path, raw)
    assert "thinking..." in (result.message.thinking or "")


@pytest.mark.asyncio
async def test_normalize_invalid_tool_call_arguments(tmp_path: Path):
    raw = _FakeResponse(
        output=[
            _FakeOutputItem(
                type="function_call",
                name="fn",
                call_id="call_x",
                arguments="bad{",
            )
        ],
    )
    result = await _normalize_response(tmp_path, raw)
    assert result.message.tool_calls[0].function.arguments == {}


@pytest.mark.asyncio
async def test_extract_usage_none(tmp_path: Path):
    result = await _extract_usage(tmp_path, None)
    assert result.prompt_tokens == 0
    assert result.completion_tokens == 0
    assert result.cache_read_tokens == 0


@pytest.mark.asyncio
async def test_extract_usage_basic(tmp_path: Path):
    usage = _FakeUsage(input_tokens=100, output_tokens=50)
    result = await _extract_usage(tmp_path, usage)
    assert result.prompt_tokens == 100
    assert result.completion_tokens == 50


@pytest.mark.asyncio
async def test_extract_usage_cached_tokens(tmp_path: Path):
    details = MagicMock()
    details.cached_tokens = 25
    usage = _FakeUsage(input_tokens=100, output_tokens=50, input_tokens_details=details)
    result = await _extract_usage(tmp_path, usage)
    assert result.cache_read_tokens == 25


@pytest.mark.asyncio
async def test_stream_arguments_preserved_when_delta_arrives_first(tmp_path: Path):
    """Simulate delta events arriving before output_item.added.

    This is the exact scenario the bug fix addresses.  If the API or a
    compatible endpoint sends function_call_arguments.delta before
    output_item.added, the accumulated arguments must survive.
    """

    item = _FakeItem(type="function_call", id="fc_abc", call_id="call_abc", name="get_weather")

    events = [
        _FakeEvent(
            type="response.function_call_arguments.delta",
            delta='{"location":',
            output_index=0,
        ),
        _FakeEvent(
            type="response.function_call_arguments.delta",
            delta=' "Paris"}',
            output_index=0,
        ),
        _FakeEvent(
            type="response.output_item.added",
            output_index=0,
            item=item,
        ),
        _FakeEvent(
            type="response.completed",
            response=_FakeResponse(
                output=[
                    _FakeOutputItem(
                        type="function_call",
                        name="get_weather",
                        call_id="call_abc",
                        arguments='{"location": "Paris"}',
                    )
                ],
                status="completed",
                usage=_FakeUsage(input_tokens=10, output_tokens=5),
            ),
        ),
    ]

    async def _fake_stream():
        for ev in events:
            yield ev

    provider = _provider(tmp_path, _client(_fake_stream()))

    deltas = []
    final: ChatResponse | None = None
    async for chunk in provider.chat_stream(
        model="gpt-4o",
        messages=[{"role": "user", "content": "weather in Paris?"}],
        tools=[],
    ):
        if isinstance(chunk, ChatResponse):
            final = chunk
        else:
            deltas.append(chunk)

    assert final is not None
    assert final.message.tool_calls is not None
    assert len(final.message.tool_calls) == 1
    tc = final.message.tool_calls[0]
    assert tc.id == "call_abc"
    assert tc.function.name == "get_weather"
    assert tc.function.arguments == {"location": "Paris"}


@pytest.mark.asyncio
async def test_stream_arguments_preserved_when_partial_delta_before_added(tmp_path: Path):
    """Even a single partial delta before output_item.added must survive."""
    item = _FakeItem(type="function_call", id="fc_x", call_id="call_x", name="search")

    events = [
        _FakeEvent(
            type="response.function_call_arguments.delta",
            delta='{"q": "test"}',
            output_index=0,
        ),
        _FakeEvent(
            type="response.output_item.added",
            output_index=0,
            item=item,
        ),
        _FakeEvent(
            type="response.completed",
            response=_FakeResponse(
                output=[
                    _FakeOutputItem(
                        type="function_call",
                        name="search",
                        call_id="call_x",
                        arguments='{"q": "test"}',
                    )
                ],
                status="completed",
            ),
        ),
    ]

    async def _fake_stream():
        for ev in events:
            yield ev

    provider = _provider(tmp_path, _client(_fake_stream()))

    final: ChatResponse | None = None
    async for chunk in provider.chat_stream(
        model="gpt-4o",
        messages=[{"role": "user", "content": "search"}],
        tools=[],
    ):
        if isinstance(chunk, ChatResponse):
            final = chunk

    assert final is not None
    assert final.message.tool_calls is not None
    assert final.message.tool_calls[0].function.arguments == {"q": "test"}


@pytest.mark.asyncio
async def test_stream_normal_order_still_works(tmp_path: Path):
    """The fix must not break the normal event order (added before delta)."""
    item = _FakeItem(type="function_call", id="fc_n", call_id="call_n", name="calc")

    events = [
        _FakeEvent(
            type="response.output_item.added",
            output_index=0,
            item=item,
        ),
        _FakeEvent(
            type="response.function_call_arguments.delta",
            delta='{"expr": "2+2"}',
            output_index=0,
        ),
        _FakeEvent(
            type="response.completed",
            response=_FakeResponse(
                output=[
                    _FakeOutputItem(
                        type="function_call",
                        name="calc",
                        call_id="call_n",
                        arguments='{"expr": "2+2"}',
                    )
                ],
                status="completed",
            ),
        ),
    ]

    async def _fake_stream():
        for ev in events:
            yield ev

    provider = _provider(tmp_path, _client(_fake_stream()))

    final: ChatResponse | None = None
    async for chunk in provider.chat_stream(
        model="gpt-4o",
        messages=[{"role": "user", "content": "2+2"}],
        tools=[],
    ):
        if isinstance(chunk, ChatResponse):
            final = chunk

    assert final is not None
    assert final.message.tool_calls is not None
    assert final.message.tool_calls[0].function.name == "calc"
    assert final.message.tool_calls[0].function.arguments == {"expr": "2+2"}


@pytest.mark.asyncio
async def test_stream_multiple_tool_calls_out_of_order(tmp_path: Path):
    """Multiple tool calls with mixed event ordering must all be correct."""
    item0 = _FakeItem(type="function_call", id="fc_a", call_id="call_a", name="f1")
    item1 = _FakeItem(type="function_call", id="fc_b", call_id="call_b", name="f2")

    events = [
        _FakeEvent(
            type="response.function_call_arguments.delta",
            delta='{"x": 1}',
            output_index=0,
        ),
        _FakeEvent(
            type="response.output_item.added",
            output_index=1,
            item=item1,
        ),
        _FakeEvent(
            type="response.function_call_arguments.delta",
            delta='{"y": 2}',
            output_index=1,
        ),
        _FakeEvent(
            type="response.output_item.added",
            output_index=0,
            item=item0,
        ),
        _FakeEvent(
            type="response.completed",
            response=_FakeResponse(
                output=[
                    _FakeOutputItem(type="function_call", name="f1", call_id="call_a", arguments='{"x": 1}'),
                    _FakeOutputItem(type="function_call", name="f2", call_id="call_b", arguments='{"y": 2}'),
                ],
                status="completed",
            ),
        ),
    ]

    async def _fake_stream():
        for ev in events:
            yield ev

    provider = _provider(tmp_path, _client(_fake_stream()))

    final: ChatResponse | None = None
    async for chunk in provider.chat_stream(
        model="gpt-4o",
        messages=[{"role": "user", "content": "multi"}],
        tools=[],
    ):
        if isinstance(chunk, ChatResponse):
            final = chunk

    assert final is not None
    assert final.message.tool_calls is not None
    assert len(final.message.tool_calls) == 2
    assert final.message.tool_calls[0].function.arguments == {"x": 1}
    assert final.message.tool_calls[1].function.arguments == {"y": 2}


async def _sampling_request(
    tmp_path: Path, model: str, think: bool, listed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    client = _client()
    await _provider(tmp_path, client).chat(
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        options={"temperature": 0.7, "top_p": 0.9},
        think=think,
        model_info=ModelInfo.from_listing(model, "openai_responses", listed or {}),
    )
    return client.responses.create.call_args.kwargs


@pytest.mark.asyncio
async def test_provider_qualified_gpt_sol_drops_sampling(tmp_path: Path):
    kwargs = await _sampling_request(tmp_path, "bedrock/openai.gpt-5.6-sol", think=False)

    assert "temperature" not in kwargs
    assert "top_p" not in kwargs


@pytest.mark.asyncio
async def test_reasoning_request_drops_sampling_for_unknown_model(tmp_path: Path):
    kwargs = await _sampling_request(tmp_path, "custom-reasoning-model", think=True, listed={"supports_thinking": True})

    assert "temperature" not in kwargs
    assert "top_p" not in kwargs
    assert kwargs["reasoning"] == {"summary": "auto"}


@pytest.mark.asyncio
async def test_reasoning_request_asks_for_auto_summary(tmp_path: Path):
    client = _client()
    await _provider(tmp_path, client).chat(
        model="gpt-5.6-luna",
        messages=[{"role": "user", "content": "hi"}],
        options={"reasoning_effort": "high"},
        think=True,
        model_info=ModelInfo.from_listing("gpt-5.6-luna", "openai_responses", {}),
    )

    assert client.responses.create.call_args.kwargs["reasoning"] == {"effort": "high", "summary": "auto"}


@pytest.mark.asyncio
async def test_unknown_non_reasoning_model_keeps_sampling(tmp_path: Path):
    kwargs = await _sampling_request(tmp_path, "custom-chat-model", think=False)

    assert kwargs["temperature"] == 0.7
    assert kwargs["top_p"] == 0.9


async def _empty_thinking_request(tmp_path: Path, model: str, think: bool) -> dict[str, Any]:
    client = _client()
    await _provider(tmp_path, client).chat(
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        options={},
        think=think,
        model_info=ModelInfo.from_listing(model, "openai_responses", {}),
    )
    return client.responses.create.call_args.kwargs


@pytest.mark.asyncio
async def test_empty_thinking_sends_the_known_default_effort(tmp_path: Path):
    kwargs = await _empty_thinking_request(tmp_path, "gpt-6-sol", think=False)

    assert kwargs["reasoning"] == {"effort": "medium"}


@pytest.mark.asyncio
async def test_empty_thinking_with_thinking_on_sends_the_default_and_asks_for_a_summary(tmp_path: Path):
    kwargs = await _empty_thinking_request(tmp_path, "gpt-6-sol", think=True)

    assert kwargs["reasoning"] == {"effort": "medium", "summary": "auto"}


@pytest.mark.asyncio
async def test_empty_thinking_on_an_automatic_model_sends_no_effort(tmp_path: Path):
    kwargs = await _empty_thinking_request(tmp_path, "gpt-5.6", think=True)

    assert kwargs["reasoning"] == {"summary": "auto"}


@pytest.mark.asyncio
async def test_empty_thinking_off_on_an_automatic_model_sends_no_reasoning(tmp_path: Path):
    kwargs = await _empty_thinking_request(tmp_path, "gpt-5.6", think=False)

    assert "reasoning" not in kwargs


@pytest.mark.asyncio
@pytest.mark.parametrize(("model", "chosen", "sent"), [
    ("gpt-5.6-luna", 4096, 4096),
    ("gpt-5.6-luna", 999_999, 128_000),
    ("gpt-5.6-luna", -1, None),
    ("custom-chat-model", 999_999, 999_999),
])
async def test_chosen_max_output_is_sent_up_to_the_model_maximum(
    tmp_path: Path, model: str, chosen: int, sent: int | None,
):
    client = _client()
    await _provider(tmp_path, client).chat(
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        options={"num_predict": chosen},
        model_info=ModelInfo.from_listing(model, "openai_responses", {}),
    )

    assert client.responses.create.call_args.kwargs.get("max_output_tokens") == sent
