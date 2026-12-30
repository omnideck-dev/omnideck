"""Tests for the concrete application-level AgentRunner."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

import pytest

from agent_runtime import AgentRuntime, AgentRunRequest, RunAdditions, RunAttachment
from agents import AgentProfile
from events import (
    AgentCompletedPayload,
    AgentEvent,
    AgentStartedPayload,
    ErrorPayload,
    StopRequestedError,
)
from skills import SkillRecord
from tool_catalog import ToolCategory
from tool_schemas import Skill
from tests.e2e._protocol import call_tool, model_script, model_tool, provider_fail, say, spawn
from tests.recording_provider import RecordingProvider
from tests.unit.agent_runtime.support import Stores, make_factory, make_runtime


class _Browser:
    def __init__(self) -> None:
        self.prepared: list[dict[str, Any]] = []

    @asynccontextmanager
    async def execution(self, **kwargs):
        self.prepared.append({
            "agent_profile_id": kwargs["agent_profile_id"], "browser_profile_id": kwargs["browser_profile_id"],
        })
        yield

    async def close(self) -> None:
        pass


def _runtime(
    stores: Stores, *, provider: RecordingProvider | None = None, browser: _Browser | None = None, extensions=(),
    base_tools=(), categories=None,
) -> AgentRuntime:
    browser = browser if browser is not None else _Browser()
    factory = make_factory(
        stores, categories, base_tools=base_tools, provider=provider if provider is not None else RecordingProvider(),
    )
    return make_runtime(
        stores, factory=factory, browser_runtime=browser, extensions=extensions,
    )


def _request(conversation_id: str, attachments=None, message: str = "hello") -> AgentRunRequest:
    return AgentRunRequest(
        conversation_id=conversation_id,
        message=message,
        attachments=attachments,
        profile_id="profile-1",
    )


async def _run(stores: Stores, conversation_id: str, message: str = "hello", **options: Any) -> list[AgentEvent]:
    runtime = _runtime(stores, **options)
    try:
        handle = await runtime.start(_request(conversation_id, message=message))
        return [record.event async for record in handle.events()]
    finally:
        await runtime.close()


def _profile() -> AgentProfile:
    return AgentProfile(
        id="profile-1",
        name="Test",
        provider="ollama",
        model="test-model",
        system_prompt="test",
        skills=[],
    )


@pytest.fixture(autouse=True)
def _saved_profile(stores: Stores) -> None:
    stores.profiles.save(_profile())


async def test_attachments_produce_model_text_and_structured_metadata(stores) -> None:
    """Attachment setup retains both model paths and user-facing metadata."""
    attachments = [
        RunAttachment(base64_encoded="aaaa", content_type="image/png", filename="a.png"),
        RunAttachment(base64_encoded="bbbb", content_type="text/csv", filename=None),
    ]
    runtime = _runtime(stores)
    try:
        handle = await runtime.start(_request("runner-attachments", attachments))
        seen = [record.event async for record in handle.events()]
    finally:
        await runtime.close()

    started = next(event.payload for event in seen if isinstance(event.payload, AgentStartedPayload))
    message = next(event.payload for event in seen if event.payload.type == "user_message")
    uploads = stores.artifacts.files_root / "uploads"
    assert message.content == "hello"
    assert [item.filename for item in message.attachments] == ["a.png", "unnamed"]
    assert message.attachments[0].path == str(uploads / "a.png")
    assert all(item.path in started.instruction for item in message.attachments)
    assert (uploads / "a.png").exists()


async def test_manager_stop_before_concrete_runner_starts_skips_setup(stores) -> None:
    """The manager-owned stop event reaches the runner's earliest checkpoint."""
    runtime = _runtime(stores)
    try:
        info = await runtime.start(_request("early-stop"))
        stream = info.events(after_seq=0)
        info.stop()
        records = [record async for record in stream]
    finally:
        await runtime.close()

    assert [record.event.payload.type for record in records] == ["turn_end"]


async def test_start_rejects_a_missing_profile_without_a_run(stores) -> None:
    runtime = _runtime(stores)
    try:
        with pytest.raises(ValueError, match="'missing' not found"):
            await runtime.start(AgentRunRequest(
                conversation_id="runner-missing-profile", message="hello", attachments=None, profile_id="missing",
            ))
        assert runtime.active_for_conversation("runner-missing-profile") is None
    finally:
        await runtime.close()
    assert stores.files.load_events("runner-missing-profile") == []


class _BrokenBrowser(_Browser):
    @asynccontextmanager
    async def execution(self, **kwargs):
        raise RuntimeError("browser unavailable")
        yield


async def test_setup_failure_is_persisted_and_ends_once(stores) -> None:
    conversation_id = "runner-setup-failure"
    stores.profiles.save(_profile())
    runtime = _runtime(stores, browser=_BrokenBrowser())
    try:
        info = await runtime.start(AgentRunRequest(
            conversation_id=conversation_id, message="hello", attachments=None, profile_id="profile-1",
        ))
        records = [record async for record in info.events(after_seq=0)]
    finally:
        await runtime.close()
    persisted = stores.files.load_events(conversation_id)

    assert [record.event.payload.type for record in records][-2:] == ["error", "turn_end"]
    assert [event["type"] for event in persisted].count("error") == 1
    error = next(record for record in records if record.event.payload.type == "error")
    assert error.event.id == next(event["id"] for event in persisted if event["type"] == "error")


async def test_tool_loop_failure_is_not_duplicated(stores) -> None:
    """A ToolLoopError keeps its specific error and one scope-owned turn_end."""
    seen = await _run(stores, "runner-tool-failure", provider_fail("usage limit reached"))
    errors = [event for event in seen if event.payload.type == "error"]

    assert len(errors) == 1
    assert errors[0].payload.message == "usage limit reached"
    assert [event.payload.type for event in seen].count("turn_end") == 1


async def test_published_events_are_forwarded_once_and_in_order(stores) -> None:
    """Runner delivery includes nested agent events without duplicates."""
    child = model_script({"thinking": "hidden", "content": "secret"})
    prompt = model_script(
        {"content": "one", "tool_calls": [model_tool("spawn_agent", instructions=child, profile="profile-1",
                                                     agent_name="NESTED")]},
        {"content": "two"},
    )

    seen = await _run(stores, "runner-event-order", prompt)

    content = [(event.payload.content, event.payload.thinking) for event in seen if event.payload.type == "content"]
    assert content == [("one", None), (None, "hidden"), ("secret", None), ("two", None)]
    completed_indexes = [index for index, event in enumerate(seen) if isinstance(event.payload, AgentCompletedPayload)]
    assert completed_indexes[-1] < len(seen) - 1
    assert seen[-1].payload.type == "turn_end"


async def test_runner_prepares_browser_from_agent_profile(stores) -> None:
    """The application runner passes the selected profile to Browser runtime."""
    stores.profiles.save(_profile().model_copy(update={"browser_profile_id": "empty"}))
    browser = _Browser()

    await _run(stores, "runner-browser-profile", browser=browser)

    assert browser.prepared == [{"agent_profile_id": "profile-1", "browser_profile_id": "empty"}]


async def test_stopped_root_lifecycle_precedes_turn_end(stores) -> None:
    """A stopped root records stopped completion before terminal delivery."""
    reached, release = asyncio.Event(), asyncio.Event()

    async def pause() -> str:
        """Wait until the test has asked the run to stop."""
        reached.set()
        await release.wait()
        return "released"

    prompt = model_script({"content": "partial", "tool_calls": [model_tool("pause")]}, {"content": "never"})
    runtime = _runtime(stores, base_tools=[pause])
    try:
        handle = await runtime.start(_request("runner-stop-order", message=prompt))
        await asyncio.wait_for(reached.wait(), 5)
        handle.stop()
        release.set()
        seen = [record.event async for record in handle.events()]
    finally:
        await runtime.close()
    root_completed = [
        event
        for event in seen
        if isinstance(event.payload, AgentCompletedPayload) and event.payload.agent_name == "Test"
    ]

    assert root_completed[-1].payload.status == "stopped"
    assert seen.index(root_completed[-1]) < len(seen) - 1
    assert seen[-1].payload.type == "turn_end"
    assert not any(event.payload.type == "content" and event.payload.content == "never" for event in seen)


class _Extension:
    def __init__(self, additions=None, closing=(), stop=False):
        self.additions = additions
        self.closing = closing
        self.stop = stop
        self.ended: list[tuple[str, bool]] = []

    async def before_run(self, request, run):
        if self.stop:
            raise StopRequestedError()
        return self.additions

    def after_run(self, request, run, result, *, shutting_down):
        self.ended.append((result.status, shutting_down))
        return self.closing


def _skill():
    async def check_the_calendar() -> str:
        """Check the calendar."""
        return "Free on Saturday"

    return Skill(id="calendar", name="Calendar", description="Read the calendar.", prompt="Use the calendar.",
                 tools=[check_the_calendar])


async def _run_with(
    stores: Stores, conversation_id: str, extension: _Extension, message: str = "hello",
    provider: RecordingProvider | None = None,
):
    runtime = _runtime(stores, provider=provider, extensions=[extension])
    try:
        handle = await runtime.start(_request(conversation_id, message=message))
        result = await handle.wait()
        return result, [record.event async for record in handle.events()]
    finally:
        await runtime.close()


async def test_run_with_no_extensions_works_as_before(stores) -> None:
    seen = await _run(stores, "runner-no-extensions")
    assert [event.payload.content for event in seen if event.payload.type == "user_message"] == ["hello"]
    assert seen[-1].payload.type == "turn_end"


async def test_before_run_adds_tools_and_opening_events(stores) -> None:
    opening = AgentEvent(payload=ErrorPayload(type="error", message="Opened"), model_text="The calendar changed.")
    provider = RecordingProvider()
    extension = _Extension(RunAdditions(skills=(_skill(),), opening_events=(opening,)))
    result, seen = await _run_with(stores, "runner-opening", extension, provider=provider)
    assert result.status == "success"
    assert "check_the_calendar" in provider.tools()
    kinds = [event.payload.type for event in seen]
    assert kinds.index("error") < kinds.index("user_message")
    persisted = stores.files.load_events("runner-opening")
    assert next(event for event in persisted if event["type"] == "error")["model_text"] == "The calendar changed."


async def test_before_run_stops_the_run_with_stop_requested(stores) -> None:
    provider = RecordingProvider()
    result, seen = await _run_with(stores, "runner-stopped", _Extension(stop=True), provider=provider)
    assert result.status == "stopped"
    assert provider.calls == []
    assert not any(event.payload.type == "user_message" for event in seen)


async def test_after_run_gets_the_result_and_shutting_down(stores) -> None:
    extension = _Extension()
    await _run_with(stores, "runner-after", extension)
    assert extension.ended == [("success", False)]


async def test_extensions_apply_only_to_the_root_execution(stores) -> None:
    provider = RecordingProvider()
    extension = _Extension(RunAdditions(skills=(_skill(),)))
    prompt = spawn(say("child done"), "profile-1", "HELPER")
    await _run_with(stores, "runner-root-only", extension, prompt, provider=provider)
    assert "check_the_calendar" in provider.tools(root=True)
    assert "check_the_calendar" not in provider.tools(root=False)
    assert len(extension.ended) == 1


async def test_closing_events_publish_before_turn_end(stores) -> None:
    closing = AgentEvent(payload=ErrorPayload(type="error", message="Closed"))
    _, seen = await _run_with(stores, "runner-closing", _Extension(closing=(closing,)))
    kinds = [event.payload.type for event in seen]
    assert kinds[-2:] == ["error", "turn_end"]
    closed = seen[-2]
    assert closed.depth == 0 and closed.agent_name == "Test"
    assert any(event["type"] == "error" and event["message"] == "Closed"
               for event in stores.files.load_events("runner-closing"))


async def test_root_run_restores_the_conversations_loaded_skills(stores) -> None:
    async def check_the_calendar() -> str:
        """Check the calendar."""
        return "Free on Saturday"

    stores.skills.save(SkillRecord(id="calendar", name="Calendar", tool_categories=["calendar"]))
    stores.files.save_loaded_skills("runner-restore", frozenset({"calendar"}))
    provider = RecordingProvider()
    categories = {"calendar": ToolCategory("calendar", "Calendar", "", [check_the_calendar])}

    await _run(stores, "runner-restore", provider=provider, categories=categories)
    assert "check_the_calendar" in provider.tools()


async def test_skills_loaded_during_a_run_are_saved_to_the_conversation(stores) -> None:
    stores.skills.save(SkillRecord(id="calendar", name="Calendar"))

    await _run(stores, "runner-persist", call_tool("load_skill", name="Calendar"))
    assert stores.files.load_loaded_skills("runner-persist") == {"calendar"}


@pytest.mark.parametrize("stop", [False, True])
async def test_stalled_child_tool_releases_parent_unless_stopped(stores, stop):
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def blocked() -> str:
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
        return "unreachable"

    factory = make_factory(stores, base_tools=[blocked])
    runtime = make_runtime(stores, factory=factory, subagent_idle_timeout=0.25)
    try:
        message = spawn(call_tool("blocked"), "profile-1", "HELPER")
        handle = await runtime.start(_request("stalled", message=message))
        await asyncio.wait_for(entered.wait(), 3)
        if stop:
            handle.stop()
        await asyncio.wait_for(handle.wait(), 3)
        events = [record.event async for record in handle.events()]
    finally:
        await runtime.close()

    assert cancelled.is_set()
    ends = [e.payload.status for e in events if e.payload.type == "agent_completed"]
    assert ends == (["stopped", "stopped"] if stop else ["error", "success"])
    if not stop:
        assert any(e.payload.type == "tool_result" and "HELPER made no progress" in e.payload.content for e in events)
