"""Unit tests for process-scoped active agent run ownership."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from integrations import IntegrationConnectionCache

from agent_runtime import (
    AgentFactory,
    AgentRuntime,
    AgentRuntimeClosedError,
    AgentRunRequest,
    InvalidRunCursorError,
    RunConflictError,
    SequencedEvent,
)
from providers import FakeProvider
from tools import MemoryStore
from tests.e2e._protocol import call_tool, provider_fail, say, spawn
from tests.held_provider import HeldProvider
from tests.short_waits import short_waits
from tests.unit.agent_runtime.support import Stores, make_factory, make_runtime

CHAT = "conversation-1"


def _request(conversation_id: str = CHAT, message: str = "hello") -> AgentRunRequest:
    return AgentRunRequest(
        conversation_id=conversation_id,
        message=message,
        attachments=None,
        profile_id="assistant",
    )


def _held_runtime(stores: Stores) -> tuple[HeldProvider, AgentRuntime]:
    provider = HeldProvider()
    return provider, make_runtime(stores, factory=make_factory(stores, provider=provider))


class _Gate:
    """An extension that holds each run before its agent starts until the test releases it."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def before_run(self, request, run):
        self.entered.set()
        await self.release.wait()

    def after_run(self, request, run, result, *, shutting_down):
        return []


class _Exploding:
    async def before_run(self, request, run):
        raise RuntimeError("setup exploded")

    def after_run(self, request, run, result, *, shutting_down):
        return []


async def _collect_stream(stream) -> list[SequencedEvent]:
    return [record async for record in stream]


def _types(records: list[SequencedEvent]) -> list[str]:
    return [record.event.payload.type for record in records]


async def test_a_run_uses_the_connections_from_when_it_started_and_the_next_run_sees_changes(stores):
    service = AsyncMock()
    service.list_connections.return_value = [{
        "id": "work", "slug": "gmail", "state": "running",
        "operation_grants": ["email.messages.search"],
    }]
    cache = IntegrationConnectionCache(service)
    cache.start()
    seen = []

    async def tool_categories(connections):
        seen.append(connections)
        return {}

    factory = AgentFactory(
        profiles=stores.profiles, skills=stores.skills, tool_categories=tool_categories, base_tools=(),
        memory=MemoryStore(stores.files.root.parent / "memory.json"), get_provider=lambda _: FakeProvider(),
    )
    gate = _Gate()
    runtime = make_runtime(stores, factory=factory, integration_cache=cache, extensions=[gate])
    try:
        await asyncio.wait_for(cache.wait_loaded(), 1)
        before = cache.snapshot()
        first = await runtime.start(_request(message=say("first")))
        await asyncio.wait_for(gate.entered.wait(), 1)
        service.list_connections.return_value = []
        await cache.refresh()
        gate.release.set()
        await first.wait()
        second = await runtime.start(_request(message=say("second")))
        await second.wait()
        assert seen == [before, ()]
        assert service.list_connections.await_count == 2
    finally:
        gate.release.set()
        await runtime.close()
        await cache.close()


async def test_stalled_child_preparation_returns_an_error_to_the_parent(stores):
    preparing_child = False

    async def tool_categories(_connections):
        nonlocal preparing_child
        if preparing_child:
            await asyncio.Event().wait()
        preparing_child = True
        return {}

    factory = AgentFactory(
        profiles=stores.profiles, skills=stores.skills, tool_categories=tool_categories, base_tools=(),
        memory=MemoryStore(stores.files.root.parent / "memory.json"), get_provider=lambda _: FakeProvider(),
    )
    runtime = make_runtime(stores, factory=factory, subagent_idle_timeout=0.25)
    try:
        handle = await runtime.start(_request(message=spawn(say("unused"), "assistant", "HELPER")))
        await asyncio.wait_for(handle.wait(), 3)
        records = await _collect_stream(handle.events())
        results = [r.event.payload.content for r in records if r.event.payload.type == "tool_result"]
        assert len(results) == 1 and "HELPER made no progress" in results[0]
        assert runtime.active_for_conversation(CHAT) is None
    finally:
        await runtime.close()


async def test_closing_a_subscription_leaves_the_run_running(stores) -> None:
    provider, runtime = _held_runtime(stores)
    try:
        handle = await runtime.start(_request())
        first_stream = handle.events(after_seq=0)
        first = await anext(first_stream)
        assert first.seq == 1
        await first_stream.aclose()
        await provider.waiting(CHAT)
        assert runtime.active_for_conversation(CHAT) is not None

        resumed = asyncio.create_task(_collect_stream(handle.events(after_seq=1)))
        provider.release(CHAT)
        records = await resumed

        assert [record.seq for record in records] == list(range(2, len(records) + 2))
        assert records[-1].event.payload.type == "turn_end"
        assert (await handle.wait()).status == "success"
        assert runtime.active_for_conversation(CHAT) is None
        assert runtime.get(handle.run_id) is None
    finally:
        await runtime.close()


async def test_second_subscriber_gets_replay_then_live_events_in_order(stores) -> None:
    provider, runtime = _held_runtime(stores)
    try:
        handle = await runtime.start(_request())
        initial = handle.events(after_seq=0)
        first = await anext(initial)
        await provider.waiting(CHAT)
        held = handle.last_seq

        replay = handle.events(after_seq=0)
        replayed = [await anext(replay) for _ in range(held)]
        assert [record.seq for record in replayed] == list(range(1, held + 1))
        assert replayed[0].event.id == first.event.id

        await initial.aclose()
        tail = asyncio.create_task(_collect_stream(replay))
        provider.release(CHAT)
        live = await tail
        assert [record.seq for record in live] == list(range(held + 1, held + 1 + len(live)))
        assert live[-1].event.payload.type == "turn_end"
    finally:
        await runtime.close()


async def test_event_ids_resolve_to_resume_sequences(stores) -> None:
    provider, runtime = _held_runtime(stores)
    try:
        handle = await runtime.start(_request())
        await provider.waiting(CHAT)
        held = handle.last_seq
        stream = handle.events(after_seq=0)
        records = [await anext(stream) for _ in range(held)]

        assert held >= 2
        assert [handle.sequence_for_event(record.event.id) for record in records] == [record.seq for record in records]
        assert handle.sequence_for_event("missing") is None
        active = runtime.active_for_conversation(CHAT)
        assert active is not None
        assert active.last_seq == held

        provider.release(CHAT)
        await _collect_stream(stream)
    finally:
        await runtime.close()


async def test_concurrent_starts_reserve_conversation_once(stores) -> None:
    runtime = make_runtime(stores)
    try:
        results = await asyncio.gather(
            runtime.start(_request(message=say("done"))),
            runtime.start(_request(message=say("done"))),
            return_exceptions=True,
        )

        handles = [result for result in results if not isinstance(result, Exception)]
        conflicts = [result for result in results if isinstance(result, RunConflictError)]
        assert len(handles) == 1
        assert len(conflicts) == 1
        assert (await handles[0].wait()).status == "success"
    finally:
        await runtime.close()


async def test_stop_before_the_agent_starts_is_not_lost(stores) -> None:
    provider, runtime = _held_runtime(stores)
    try:
        handle = await runtime.start(_request())
        stream = handle.events(after_seq=0)

        handle.stop()
        records = await _collect_stream(stream)
        assert _types(records) == ["turn_end"]
        assert (await handle.wait()).status == "stopped"
        assert provider.requests == []
    finally:
        await runtime.close()


async def test_runtime_reports_an_unexpected_failure_before_the_agent_starts(stores) -> None:
    runtime = make_runtime(stores, extensions=[_Exploding()])
    try:
        handle = await runtime.start(_request())
        records = await _collect_stream(handle.events(after_seq=0))

        assert _types(records) == ["error", "turn_end"]
        assert (await handle.wait()).status == "error"
        assert runtime.active_for_conversation(CHAT) is None
    finally:
        await runtime.close()


async def test_a_failed_run_has_one_error_and_one_turn_end(stores) -> None:
    runtime = make_runtime(stores)
    try:
        handle = await runtime.start(_request(message=provider_fail("provider unavailable")))
        records = await _collect_stream(handle.events(after_seq=0))

        assert (await handle.wait()).status == "error"
        assert [record for record in records if record.event.payload.type == "error" and not record.event.depth]
        assert len([record for record in records if record.event.payload.type == "error"]) == 1
        assert _types(records).count("turn_end") == 1
        assert records[-1].event.payload.type == "turn_end"
    finally:
        await runtime.close()


async def test_a_finished_run_has_one_turn_end(stores) -> None:
    runtime = make_runtime(stores)
    try:
        handle = await runtime.start(_request(message=say("done")))
        records = await _collect_stream(handle.events(after_seq=0))

        assert _types(records).count("turn_end") == 1
        assert records[-1].event.payload.type == "turn_end"
    finally:
        await runtime.close()


async def test_fast_completion_is_pruned_but_initial_subscription_finishes(stores) -> None:
    runtime = make_runtime(stores)
    try:
        handle = await runtime.start(_request(message=say("done")))
        stream = handle.events(after_seq=0)

        records = await _collect_stream(stream)

        assert records[-1].event.payload.type == "turn_end"
        assert runtime.get(handle.run_id) is None
    finally:
        await runtime.close()


async def test_invalid_and_unknown_cursors_are_rejected(stores) -> None:
    provider, runtime = _held_runtime(stores)
    try:
        handle = await runtime.start(_request())

        with pytest.raises(InvalidRunCursorError):
            handle.events(after_seq=-1)
        with pytest.raises(InvalidRunCursorError):
            handle.events(after_seq=handle.last_seq + 1)
        assert runtime.get("run_missing") is None

        provider.release(CHAT)
        await handle.wait()
    finally:
        await runtime.close()


async def test_close_requests_stop_and_rejects_new_work(stores) -> None:
    provider, runtime = _held_runtime(stores)
    handle = await runtime.start(_request())
    await provider.waiting(CHAT)

    await runtime.close()

    assert (await handle.wait()).status == "stopped"
    assert runtime.active_for_conversation(CHAT) is None
    with pytest.raises(AgentRuntimeClosedError):
        await runtime.start(_request("conversation-2"))


async def test_close_cancels_a_run_after_the_shutdown_timeout(stores) -> None:
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def wait_for_ever() -> str:
        """Wait until cancelled."""
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return "never"

    runtime = make_runtime(stores, factory=make_factory(stores, base_tools=[wait_for_ever]))
    await runtime.start(_request(message=call_tool("wait_for_ever")))
    await started.wait()

    with short_waits():
        await runtime.close()

    assert cancelled.is_set()
    assert runtime.active_for_conversation(CHAT) is None


async def test_run_observation_failure_cannot_fail_start_and_unsubscribes(stores) -> None:
    _provider, runtime = _held_runtime(stores)
    seen = []

    def broken(handle):
        seen.append(handle.conversation_id)
        raise ValueError("observer failure")

    try:
        with runtime.observe_runs(broken) as active:
            assert active == ()
            handle = await runtime.start(AgentRunRequest("one", "hello", None, "assistant"))
        second = await runtime.start(AgentRunRequest("two", "hello", None, "assistant"))
        assert seen == ["one"]
        handle.stop()
        second.stop()
        await handle.wait()
        await second.wait()
    finally:
        await runtime.close()
