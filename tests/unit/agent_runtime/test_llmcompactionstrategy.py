"""LLM compaction: what the summarizer is asked, and what the strategy publishes."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agent_core import AgentCapabilities, ContextStats, ExecutionContext
from events import AgentEvent, CompactionPayload, ExecutionControl
from llm import ChatMessage, ChatResponse, ProviderError
from conversations import ConversationHistory
from agent_runtime import LLMCompactionStrategy

ROOT = "root.helper.1"
OPTIONS = {"num_ctx": 32768, "temperature": 0.3}


class _Sink:
    def __init__(self) -> None:
        self.events: list[AgentEvent] = []

    def add_event(self, event: AgentEvent) -> None:
        self.events.append(event)

    def subscribe(self, handler: Any) -> None:
        pass

    def unsubscribe(self, handler: Any) -> None:
        pass

    def compactions(self) -> list[CompactionPayload]:
        return [event.payload for event in self.events if isinstance(event.payload, CompactionPayload)]


class _Summarizer:
    def __init__(self, *replies: str, error: Exception | None = None) -> None:
        self.replies = list(replies)
        self.error = error
        self.requests: list[dict[str, Any]] = []

    async def chat(self, **kwargs: Any) -> ChatResponse:
        self.requests.append(kwargs)
        if self.error is not None:
            raise self.error
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return ChatResponse(message=ChatMessage(content=reply), done_reason="stop")

    def texts(self) -> list[str]:
        return [request["messages"][1]["content"] for request in self.requests]


@contextmanager
def _bound(sink: _Sink) -> Iterator[None]:
    context = ExecutionContext(
        execution_id=ROOT, conversation_id="c1", run_id="r1", event_sink=sink, control=ExecutionControl(),
    )
    with context.bind("Helper", AgentCapabilities([])):
        yield


def _event(type_: str, evt_id: str, second: int, agent_id: str = ROOT, **fields: Any) -> dict[str, Any]:
    return {
        "id": evt_id, "type": type_, "timestamp": f"2026-01-01T00:{second // 60:02d}:{second % 60:02d}",
        "conversation_id": "c1", "agent_id": agent_id, "depth": 0, **fields,
    }


def started(evt_id: str, second: int = 0, agent_id: str = ROOT) -> dict[str, Any]:
    return _event("agent_started", evt_id, second, agent_id, agent_name="Helper", parent_agent_id=None)


def user(evt_id: str, content: str, second: int, agent_id: str = ROOT) -> dict[str, Any]:
    return _event("user_message", evt_id, second, agent_id, content=content, attachments=[])


def step(evt_id: str, second: int, content: str = "", tools: tuple[str, ...] = (), agent_id: str = ROOT) -> dict[str, Any]:
    calls = [{"id": f"{evt_id}-{name}", "name": name, "arguments": {}} for name in tools]
    return _event("iteration", evt_id, second, agent_id, content=content or None, tool_calls=calls)


def tool(evt_id: str, name: str, content: str, second: int) -> dict[str, Any]:
    return _event("tool_result", evt_id, second, tool_name=name, tool_call_id=None, content=content)


def notice(evt_id: str, text: str, second: int) -> dict[str, Any]:
    return _event("goal", evt_id, second, content="", model_text=text)


def compaction(evt_id: str, summary: str, kept_from_id: str, kept_to_id: str, second: int) -> dict[str, Any]:
    return _event(
        "compaction", evt_id, second, kept_from_id=kept_from_id, kept_to_id=kept_to_id,
        summary_text=summary, user_intent_summary=None,
    )


def _history(*events: dict[str, Any]) -> ConversationHistory:
    history = ConversationHistory("You are helpful.", conversation_id="c1")
    history.seed_events(list(events))
    return history


def _configured() -> SimpleNamespace:
    data = {
        "compaction_provider": "summary-provider",
        "compaction_model": "settings-model",
        "compaction_options": OPTIONS,
    }
    return SimpleNamespace(load=lambda: dict(data))


async def _apply(
    history: ConversationHistory,
    summarizer: _Summarizer,
    *,
    keep_recent_groups: int = 1,
    summary_model: str | None = None,
    unload: AsyncMock | None = None,
    settings: SimpleNamespace | None = None,
) -> tuple[_Sink, list[str]]:
    sink = _Sink()
    providers: list[str] = []

    def get_provider(name: str) -> Any:
        providers.append(name)
        return summarizer

    strategy = LLMCompactionStrategy(
        threshold=0.5,
        keep_recent_groups=keep_recent_groups,
        summary_model=summary_model,
        get_provider=get_provider,
        unload_model=unload if unload is not None else AsyncMock(),
        settings=settings if settings is not None else _configured(),
    )
    with _bound(sink):
        await strategy.apply(history, ContextStats(context_used=20000, context_limit=30000))
    return sink, providers


def _one_task_history() -> ConversationHistory:
    return _history(
        started("as1"),
        user("u1", "Plan the reunion", 1),
        step("i1", 5, content="Looked at the calendar"),
        step("i2", 10, tools=("run_bash_cmd",)),
        tool("t2", "run_bash_cmd", "venues.csv has 12 rows", 15),
        step("i3", 65, content="Here is the plan"),
    )


@pytest.mark.unit
async def test_compaction_summarizes_old_steps_with_the_configured_model():
    summarizer = _Summarizer("The user is planning a reunion.")
    unload = AsyncMock()

    sink, providers = await _apply(_one_task_history(), summarizer, unload=unload)

    (request,) = summarizer.requests
    assert providers == ["summary-provider"]
    assert request["model"] == "settings-model"
    assert request["options"] == OPTIONS
    assert request["think"] is False
    text = summarizer.texts()[0]
    assert "Assistant: Looked at the calendar" in text
    assert "[Called: run_bash_cmd" in text
    assert "Tool (run_bash_cmd): venues.csv has 12 rows" in text
    assert "Here is the plan" not in text
    assert "Plan the reunion" not in text
    unload.assert_awaited_once_with("settings-model")

    (payload,) = sink.compactions()
    assert payload.summary_text == "The user is planning a reunion."
    assert payload.kept_from_id == "i3"
    assert payload.kept_to_id == "i3"
    assert payload.user_intent_summary is None


@pytest.mark.unit
async def test_compaction_payload_reports_what_was_compacted():
    summary = "line one\nline two\nline three"

    sink, _ = await _apply(_one_task_history(), _Summarizer(summary))

    stats = sink.compactions()[0].stats
    assert stats.scope.user_messages == 1
    assert stats.scope.iterations == 2
    assert stats.scope.tool_results == 1
    assert stats.spanned_seconds == pytest.approx(15.0)
    assert stats.model == "settings-model"
    assert stats.input_char_count == len("Looked at the calendar") + len("venues.csv has 12 rows")
    assert stats.elapsed_seconds >= 0
    assert (stats.summary_chars, stats.summary_tokens, stats.summary_lines) == (28, 7, 3)
    assert stats.context_before == 20000
    assert stats.context_limit == 30000
    assert stats.context_after == 20000 - stats.input_char_count // 4 + 7
    assert stats.saved_tokens == 20000 - stats.context_after


@pytest.mark.unit
async def test_constructor_model_overrides_the_setting():
    summarizer = _Summarizer("Summary.")

    sink, _ = await _apply(_one_task_history(), summarizer, summary_model="override-model")

    assert summarizer.requests[0]["model"] == "override-model"
    assert sink.compactions()[0].stats.model == "override-model"


@pytest.mark.unit
async def test_compaction_never_writes_to_history_directly():
    history = _one_task_history()
    before = history.recorded_events

    await _apply(history, _Summarizer("Summary."))

    assert history.recorded_events == before


@pytest.mark.unit
async def test_compaction_without_a_configured_model_does_nothing():
    summarizer = _Summarizer("Summary.")
    unload = AsyncMock()

    sink, providers = await _apply(
        _one_task_history(), summarizer, unload=unload, settings=SimpleNamespace(load=dict),
    )

    assert summarizer.requests == []
    assert providers == []
    assert sink.events == []
    unload.assert_not_awaited()


@pytest.mark.unit
async def test_compaction_failure_raises_with_user_facing_message():
    summarizer = _Summarizer(error=ProviderError("rate limited (status code: 429)", retryable=True))
    unload = AsyncMock()

    with pytest.raises(ProviderError) as excinfo:
        await _apply(_one_task_history(), summarizer, unload=unload)

    assert excinfo.value.retryable is True
    message = str(excinfo.value)
    assert "settings-model" in message
    assert "rate limited" in message
    assert "Settings" in message
    unload.assert_awaited_once_with("settings-model")


@pytest.mark.unit
async def test_prior_summary_is_passed_once_and_not_counted_again():
    history = _history(
        started("as1"),
        user("u1", "Plan the reunion", 1),
        step("i1", 5, content="Old step"),
        step("i2", 10, content="Kept step"),
        compaction("c1", "Earlier work on venues.", "i2", "i2", 12),
        step("i3", 20, content="Newer step"),
        step("i4", 30, content="Latest step"),
    )
    summarizer = _Summarizer("Merged summary.")

    sink, _ = await _apply(history, summarizer)

    text = summarizer.texts()[0]
    assert text.startswith("PRIOR SUMMARY")
    assert text.count("Earlier work on venues.") == 1
    new_part = text.split("NEW MESSAGES since last compaction:")[1]
    assert "Earlier work on venues." not in new_part
    assert "Assistant: Kept step" in new_part
    assert "Assistant: Newer step" in new_part
    assert "Old step" not in text
    (payload,) = sink.compactions()
    assert payload.kept_from_id == "i4"
    assert payload.stats.scope.iterations == 1
    assert payload.stats.scope.user_messages == 0


@pytest.mark.unit
async def test_kept_bounds_and_scope_span_turns_and_profile_switches():
    history = _history(
        started("as1", 0, "root.code_expert.1"),
        user("u1", "Fix the bug", 1, "root.code_expert.1"),
        step("i1", 5, content="Found it", agent_id="root.code_expert.1"),
        started("as2", 60, "root.small_window.2"),
        user("u2", "Now add a test", 60, "root.small_window.2"),
        step("i2", 65, content="Added the test", agent_id="root.small_window.2"),
        started("as3", 120, "root.small_window.3"),
        user("u3", "Run it", 120, "root.small_window.3"),
        step("i3", 125, content="It passes", agent_id="root.small_window.3"),
    )

    sink, _ = await _apply(history, _Summarizer("Summary.", "Intent."), keep_recent_groups=2)

    (payload,) = sink.compactions()
    assert payload.kept_from_id == "i2"
    assert payload.kept_to_id == "i3"
    assert payload.stats.scope.user_messages == 2
    assert payload.stats.scope.iterations == 1


@pytest.mark.unit
async def test_intent_merge_reads_user_messages_only_and_skips_app_notices():
    history = _history(
        started("as1"),
        user("u1", "Plan the reunion", 1),
        notice("n1", "A run started.", 2),
        step("i1", 5, content="Looked at dates"),
        user("u2", "Use the park", 10),
        step("i2", 15, content="Booked the park"),
        step("i3", 20, content="All set"),
    )
    summarizer = _Summarizer("Summary.", "The user wants a reunion in the park.")

    sink, _ = await _apply(history, summarizer)

    assert len(summarizer.requests) == 2
    intent_text = summarizer.texts()[1]
    assert "--- Message 1 ---\nPlan the reunion" in intent_text
    assert "--- Message 2 ---\nUse the park" in intent_text
    assert "Message 3" not in intent_text
    assert "A run started." not in intent_text
    assert summarizer.requests[1]["options"]["temperature"] == 0
    assert sink.compactions()[0].user_intent_summary == "The user wants a reunion in the park."


def _default_unload_strategy() -> LLMCompactionStrategy:
    return LLMCompactionStrategy(
        threshold=0.5, keep_recent_groups=1, get_provider=lambda _: _Summarizer("Summary."), settings=_configured(),
    )


async def _apply_default_unload() -> None:
    with _bound(_Sink()):
        await _default_unload_strategy().apply(
            _one_task_history(), ContextStats(context_used=20000, context_limit=30000),
        )


@pytest.mark.unit
async def test_default_unload_stops_the_model_with_ollama():
    proc = MagicMock()
    proc.communicate = AsyncMock(return_value=(b"", b""))
    with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)) as spawn:
        await _apply_default_unload()

    spawn.assert_awaited_once_with(
        "ollama", "stop", "settings-model", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    proc.communicate.assert_awaited_once()


@pytest.mark.unit
async def test_default_unload_kills_ollama_when_it_hangs():
    proc = MagicMock()
    proc.communicate = AsyncMock(side_effect=TimeoutError)
    proc.wait = AsyncMock()
    with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
        await _apply_default_unload()

    proc.kill.assert_called_once()
    proc.wait.assert_awaited_once()


@pytest.mark.unit
async def test_default_unload_tolerates_missing_ollama():
    with patch("asyncio.create_subprocess_exec", AsyncMock(side_effect=OSError("ollama not found"))):
        await _apply_default_unload()
