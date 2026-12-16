"""send() queues a message for a working agent and starts a run otherwise."""

import asyncio

import pytest

from events import AgentEvent, UserMessagePayload
from tests.e2e._protocol import provider_fail
from tests.provider_clients import provider_client
from tests.held_api import HeldApi
from tests.unit.agent_runtime.support import Stores, make_factory, make_runtime
from agent_runtime import AgentRunRequest, AgentRuntime, AttachmentsWhileRunningError, QueuedMessage, RunAttachment

CHAT = "chat"


def request(message="hello", attachments=None):
    return AgentRunRequest(CHAT, message, attachments, "assistant")


def held_runtime(stores: Stores) -> tuple[HeldApi, AgentRuntime, list[AgentEvent]]:
    """A runtime whose model calls wait for release, and every event its runs publish."""
    provider = HeldApi()
    runtime = make_runtime(stores, factory=make_factory(stores, client=provider_client(provider)))
    events: list[AgentEvent] = []
    runtime.observe_events(lambda _conversation_id, event: events.append(event))
    return provider, runtime, events


def payloads(events, kind):
    return [event.payload for event in events if event.payload.type == kind]


def queued_read(events, nudge_id):
    return [p for p in payloads(events, "user_message") if p.nudge_id == nudge_id]


async def test_send_starts_a_run_when_the_agent_is_idle_and_queues_while_it_works(stores):
    provider, runtime, events = held_runtime(stores)
    try:
        handle = await runtime.send(request())
        await provider.waiting(CHAT)
        queued = await runtime.send(request("also check the weather"))
        assert isinstance(queued, QueuedMessage)
        assert queued.run_id == handle.run_id
        (event,) = payloads(events, "nudge_queued")
        assert (event.nudge_id, event.content, event.context) == (queued.nudge_id, "also check the weather", [])
        provider.release(CHAT)
        await handle.wait()
        read = queued_read(events, queued.nudge_id)
        assert len(read) == 1 and read[0].is_nudge
        assert payloads(events, "nudge_removed") == []
        assert len(payloads(events, "turn_end")) == 1
    finally:
        provider.release(CHAT)
        await runtime.close()


async def test_send_with_files_while_the_agent_works_is_refused(stores):
    provider, runtime, events = held_runtime(stores)
    try:
        await runtime.send(request())
        await provider.waiting(CHAT)
        files = [RunAttachment(base64_encoded="aGk=", content_type="text/plain", filename="a.txt")]
        with pytest.raises(AttachmentsWhileRunningError, match="Files can be sent after the agent finishes."):
            await runtime.send(request("see attached", files))
        assert payloads(events, "nudge_queued") == []
    finally:
        provider.release(CHAT)
        await runtime.close()


async def test_remove_nudge_works_before_the_agent_reads_it_and_fails_after(stores):
    provider, runtime, events = held_runtime(stores)
    try:
        handle = await runtime.send(request())
        await provider.waiting(CHAT)
        removed = await runtime.send(request("never mind"))
        kept = await runtime.send(request("keep this"))
        assert handle.remove_nudge(removed.nudge_id)
        assert not handle.remove_nudge(removed.nudge_id)
        (event,) = payloads(events, "nudge_removed")
        assert (event.nudge_id, event.reason) == (removed.nudge_id, "removed")
        provider.release(CHAT)
        await handle.wait()
        assert not handle.remove_nudge(kept.nudge_id)
        assert [p.content for p in payloads(events, "user_message") if p.is_nudge] == ["keep this"]
    finally:
        provider.release(CHAT)
        await runtime.close()


@pytest.mark.parametrize("ending", ["stop", "error"])
async def test_run_end_returns_every_unread_message(ending, stores):
    provider, runtime, events = held_runtime(stores)
    try:
        handle = await runtime.send(request(provider_fail("provider failed") if ending == "error" else "hello"))
        await provider.waiting(CHAT)
        first = await runtime.send(request("one"))
        second = await runtime.send(request("two"))
        if ending == "stop":
            handle.cancel()
        else:
            provider.release(CHAT)
        result = await handle.wait()
        assert result.status == ("stopped" if ending == "stop" else "error")
        returned = payloads(events, "nudge_removed")
        assert [(p.nudge_id, p.reason) for p in returned] == [(first.nudge_id, "returned"), (second.nudge_id, "returned")]
        assert events[-1].payload.type == "turn_end"
    finally:
        provider.release(CHAT)
        await runtime.close()


async def test_send_while_the_run_is_ending_starts_a_new_run(stores):
    provider, runtime, events = held_runtime(stores)
    try:
        first = await runtime.send(request())
        await provider.waiting(CHAT)
        first.stop()
        second = runtime.send(request("next"))
        provider.release(CHAT)
        started = await asyncio.wait_for(second, 5)
        assert not isinstance(started, QueuedMessage)
        assert started.run_id != first.run_id
        await started.wait()
        assert [p.content for p in payloads(events, "user_message")] == ["hello", "next"]
    finally:
        provider.release(CHAT)
        await runtime.close()


async def test_observe_events_sees_every_published_event_until_unsubscribed(stores):
    runtime = make_runtime(stores)
    seen = []
    stop = runtime.observe_events(lambda conversation_id, event: seen.append((conversation_id, event.payload.type)))
    try:
        await (await runtime.send(request())).wait()
        assert (CHAT, "turn_end") in seen
        stop()
        count = len(seen)
        await (await runtime.send(request())).wait()
        assert len(seen) == count
    finally:
        await runtime.close()


async def test_a_failing_event_observer_does_not_break_the_run(stores):
    runtime = make_runtime(stores)

    def broken(_conversation_id, _event):
        raise RuntimeError("observer bug")

    runtime.observe_events(broken)
    try:
        assert (await (await runtime.send(request())).wait()).status == "success"
    finally:
        await runtime.close()


async def test_queued_message_keeps_its_model_text(stores):
    provider, runtime, events = held_runtime(stores)
    try:
        handle = await runtime.send(request())
        await provider.waiting(CHAT)
        queued = await runtime.send(AgentRunRequest(
            CHAT, "Saturday", None, "assistant", model_text="[Answers to your goal questions]",
        ))
        assert isinstance(queued, QueuedMessage)
        provider.release(CHAT)
        await handle.wait()
        (read,) = [event for event in events if getattr(event.payload, "nudge_id", None) == queued.nudge_id
                   and event.payload.type == "user_message"]
        assert read.payload.content == "Saturday"
        assert read.model_text == "[Answers to your goal questions]"
    finally:
        provider.release(CHAT)
        await runtime.close()


def test_user_message_nudge_id_defaults_to_none():
    assert UserMessagePayload(type="user_message", content="hi").nudge_id is None
