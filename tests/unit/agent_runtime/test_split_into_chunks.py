"""Long compaction input is summarized in chunks that never split a tool call from its results."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from agent_core import AgentCapabilities, ContextStats, ExecutionContext
from events import AgentEvent, CompactionPayload, ExecutionControl
from llm import ChatMessage, ChatResponse
from conversations import ConversationHistory
from agent_runtime import LLMCompactionStrategy

ROOT = "root.helper.1"


class _Sink:
    def __init__(self) -> None:
        self.events: list[AgentEvent] = []

    def add_event(self, event: AgentEvent) -> None:
        self.events.append(event)

    def subscribe(self, handler: Any) -> None:
        pass

    def unsubscribe(self, handler: Any) -> None:
        pass


class _Summarizer:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def chat(self, **kwargs: Any) -> ChatResponse:
        self.texts.append(kwargs["messages"][1]["content"])
        return ChatResponse(message=ChatMessage(content=f"summary {len(self.texts)}"), done_reason="stop")


def _event(type_: str, evt_id: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": evt_id, "type": type_, "timestamp": "2026-01-01T00:00:00",
        "conversation_id": "c1", "agent_id": ROOT, "depth": 0, **fields,
    }


def _user(evt_id: str, content: str) -> dict[str, Any]:
    return _event("user_message", evt_id, content=content, attachments=[])


def _step(evt_id: str, content: str = "", tools: tuple[str, ...] = ()) -> dict[str, Any]:
    calls = [{"id": f"{evt_id}-{name}", "name": name, "arguments": {}} for name in tools]
    return _event("iteration", evt_id, content=content or None, tool_calls=calls)


def _tool(evt_id: str, name: str) -> dict[str, Any]:
    return _event("tool_result", evt_id, tool_name=name, tool_call_id=f"{name}-call", content=f"output of {name} " * 5)


async def _compact(*body: dict[str, Any], num_ctx: int = 100) -> tuple[_Summarizer, CompactionPayload]:
    settings = {
        "compaction_provider": "summary-provider",
        "compaction_model": "summary-model",
        "compaction_options": {"num_ctx": num_ctx},
    }
    history = ConversationHistory("system", conversation_id="c1")
    history.seed_events([
        _event("agent_started", "as1", agent_name="Helper", parent_agent_id=None),
        _user("u1", "Audit the repo"),
        *body,
        _step("last", content="Done"),
    ])
    summarizer = _Summarizer()
    sink = _Sink()
    strategy = LLMCompactionStrategy(
        threshold=0.5, keep_recent_groups=1, get_provider=lambda _: summarizer, unload_model=AsyncMock(),
        settings=SimpleNamespace(load=lambda: settings),
    )
    context = ExecutionContext(
        execution_id=ROOT, conversation_id="c1", run_id="r1", event_sink=sink, control=ExecutionControl(),
    )
    with context.bind("Helper", AgentCapabilities([])):
        await strategy.apply(history, ContextStats(context_used=900, context_limit=1000))
    (payload,) = [event.payload for event in sink.events if isinstance(event.payload, CompactionPayload)]
    return summarizer, payload


@pytest.mark.unit
async def test_short_input_is_summarized_in_one_call():
    summarizer, payload = await _compact(_step("i1", content="Read the readme"), num_ctx=32768)

    assert len(summarizer.texts) == 1
    assert payload.summary_text == "summary 1"


@pytest.mark.unit
async def test_long_input_is_chunked_then_merged():
    summarizer, payload = await _compact(
        _step("i1", content="a" * 80),
        _step("i2", content="b" * 80),
        _step("i3", content="c" * 80),
        _step("i4", content="d" * 80),
    )

    *chunks, merge = summarizer.texts
    assert len(chunks) >= 2
    assert all(f"[Summary of part {n}/{len(chunks)}]" in merge for n in range(1, len(chunks) + 1))
    assert payload.summary_text == f"summary {len(summarizer.texts)}"
    joined = "".join(chunks)
    assert all(letter * 80 in joined for letter in "abcd")


@pytest.mark.unit
async def test_tool_results_stay_in_the_chunk_of_their_call():
    summarizer, _ = await _compact(
        _step("i1", content="x" * 80),
        _step("i2", tools=("t1", "t2", "t3", "t4", "t5")),
        *[_tool(f"r{n}", f"t{n}") for n in range(1, 6)],
        _step("i3", content="y" * 80),
        _step("i4", tools=("grep",)),
        _tool("r6", "grep"),
    )

    *chunks, _merge = summarizer.texts
    assert len(chunks) >= 2
    for chunk in chunks:
        if "Tool (" in chunk:
            assert "[Called:" in chunk
            assert chunk.index("[Called:") < chunk.index("Tool (")
    (holder,) = [chunk for chunk in chunks if "Tool (t1)" in chunk]
    assert all(f"Tool (t{n})" in holder for n in range(1, 6))
    (grep_chunk,) = [chunk for chunk in chunks if "Tool (grep)" in chunk]
    assert "[Called: grep" in grep_chunk
