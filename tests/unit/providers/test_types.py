"""Tests for provider response model round-trip serialization."""

import pytest

from providers import ChatMessage, ChatResponse, TokenUsage, ToolCall, ToolCallFunction

pytestmark = pytest.mark.unit


def test_tool_call_function_basic_creation():
    f = ToolCallFunction(name="search", arguments={"query": "test"})
    assert f.name == "search"
    assert f.arguments == {"query": "test"}


def test_tool_call_function_empty_arguments():
    f = ToolCallFunction(name="noop", arguments={})
    assert f.arguments == {}


def test_tool_call_with_id():
    tc = ToolCall(
        id="call_123",
        function=ToolCallFunction(name="search", arguments={"q": "hi"}),
    )
    assert tc.id == "call_123"
    assert tc.function.name == "search"


def test_tool_call_without_id():
    tc = ToolCall(
        function=ToolCallFunction(name="search", arguments={}),
    )
    assert tc.id is None


def test_chat_message_content_only():
    msg = ChatMessage(content="hello")
    assert msg.content == "hello"
    assert msg.thinking is None
    assert msg.tool_calls is None


def test_chat_message_with_tool_calls():
    tc = ToolCall(function=ToolCallFunction(name="fn", arguments={}))
    msg = ChatMessage(tool_calls=[tc])
    assert msg.content is None
    assert len(msg.tool_calls) == 1


def test_chat_message_with_thinking():
    msg = ChatMessage(content="answer", thinking="reasoning")
    assert msg.thinking == "reasoning"


def test_token_usage_defaults():
    u = TokenUsage()
    assert u.prompt_tokens == 0
    assert u.completion_tokens == 0


def test_token_usage_explicit_values():
    u = TokenUsage(prompt_tokens=100, completion_tokens=50)
    assert u.prompt_tokens == 100
    assert u.completion_tokens == 50


def test_chat_response_minimal():
    r = ChatResponse(message=ChatMessage(content="hi"))
    assert r.message.content == "hi"
    assert r.usage.prompt_tokens == 0
    assert r.done_reason is None
    assert r.raw is None


def test_chat_response_round_trip_json():
    tc = ToolCall(
        id="call_1",
        function=ToolCallFunction(name="browse", arguments={"url": "example.com"}),
    )
    r = ChatResponse(
        message=ChatMessage(content="result", thinking="thought", tool_calls=[tc]),
        usage=TokenUsage(prompt_tokens=500, completion_tokens=100),
        done_reason="stop",
    )
    data = r.model_dump(mode="json")
    restored = ChatResponse.model_validate(data)
    assert restored.message.content == "result"
    assert restored.message.thinking == "thought"
    assert len(restored.message.tool_calls) == 1
    assert restored.message.tool_calls[0].id == "call_1"
    assert restored.usage.prompt_tokens == 500
    assert restored.done_reason == "stop"


def test_chat_response_raw_field_arbitrary_type():
    """raw can hold any provider-specific response object."""
    sentinel = object()
    r = ChatResponse(message=ChatMessage(), raw=sentinel)
    assert r.raw is sentinel
