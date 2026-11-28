"""Tests for the concrete application-level AgentRunner."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock

import pytest

from agent_runtime import AgentRuntime, AgentRunRequest, ProfileUnavailableError, RunAdditions, RunAttachment
from agents import AgentProfile
from settings import load_config
from events import (
    AgentCompletedPayload,
    AgentEvent,
    AgentStartedPayload,
    ErrorPayload,
    StopRequestedError,
    publish_event,
)
from agent_core import ExecutionContext, ExecutionResult, ToolLoopError, agent_span
from skills import SkillRecord
from tool_schemas import Skill
from tests.unit.agent_runtime.support import Stores, make_factory, make_runner, make_runtime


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


async def _succeed(**_kwargs: Any) -> ExecutionResult:
    return ExecutionResult("success")


def _runtime(stores: Stores, execute=_succeed, *, browser: _Browser | None = None, extensions=()) -> AgentRuntime:
    class _Executor:
        async def execute(self, **kwargs: Any) -> ExecutionResult:
            return await execute(**kwargs)

    runner = make_runner(
        stores,
        browser_runtime=browser if browser is not None else _Browser(),
        executor=_Executor,
    )
    return make_runtime(runner, stores, resolve_profile=make_factory(stores).resolve_profile, extensions=extensions)


def _content(content: str, thinking: str | None = None) -> AgentEvent:
    return AgentEvent.model_validate({"payload": {"type": "content", "content": content, "thinking": thinking}})


def _request(conversation_id: str, attachments=None) -> AgentRunRequest:
    return AgentRunRequest(
        conversation_id=conversation_id,
        message="hello",
        attachments=attachments,
        profile_id="profile-1",
    )


async def _run(stores: Stores, conversation_id: str, execute=_succeed, **options: Any) -> list[AgentEvent]:
    runtime = _runtime(stores, execute, **options)
    try:
        handle = await runtime.start(_request(conversation_id))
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


async def test_attachments_produce_model_text_and_structured_metadata(tmp_path, stores) -> None:
    """Attachment setup retains both model paths and user-facing metadata."""
    load_config().virtual_computer.home_dir = str(tmp_path / "home")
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
    uploads = tmp_path / "home" / "uploads"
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
        with pytest.raises(ProfileUnavailableError, match="'missing' not found"):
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

    async def _failing_execute(**_kwargs: Any) -> None:
        publish_event(AgentEvent(payload=ErrorPayload(type="error", message="usage limit reached")))
        raise ToolLoopError("usage limit reached")

    seen = await _run(stores, "runner-tool-failure", _failing_execute)
    errors = [event for event in seen if event.payload.type == "error"]

    assert len(errors) == 1
    assert errors[0].payload.message == "usage limit reached"
    assert [event.payload.type for event in seen].count("turn_end") == 1


async def test_published_events_are_forwarded_once_and_in_order(stores) -> None:
    """Runner delivery includes nested lifecycle without duplicate events."""

    async def _fake_tool_loop(*, context: ExecutionContext, **_kwargs: Any) -> ExecutionResult:
        publish_event(_content("one"))
        await asyncio.sleep(0)
        nested = ExecutionContext(
            execution_id=f"{context.execution_id}.nested", agent_name="nested",
            conversation_id=context.conversation_id, run_id=context.run_id, event_sink=context.event_sink,
            control=context.control, parent_execution_id=context.execution_id, ancestors=context.frames,
        )
        async with agent_span(nested):
            publish_event(_content("secret", thinking="hidden"))
        return ExecutionResult("success")

    seen = await _run(stores, "runner-event-order", _fake_tool_loop)

    content = [(event.payload.content, event.payload.thinking) for event in seen if event.payload.type == "content"]
    assert content == [("one", None), ("secret", "hidden")]
    assert any(
        isinstance(event.payload, AgentStartedPayload) and event.payload.agent_name == "nested" for event in seen
    )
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

    async def _stopped_tool_loop(**_kwargs: Any) -> None:
        publish_event(_content("partial"))
        raise StopRequestedError

    seen = await _run(stores, "runner-stop-order", _stopped_tool_loop)
    root_completed = [
        event
        for event in seen
        if isinstance(event.payload, AgentCompletedPayload) and event.payload.agent_name == "TEST"
    ]

    assert root_completed[-1].payload.status == "stopped"
    assert seen.index(root_completed[-1]) < len(seen) - 1
    assert seen[-1].payload.type == "turn_end"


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


async def _run_with(stores: Stores, conversation_id: str, extension: _Extension, execute=None):
    async def default_execute(**kwargs):
        return ExecutionResult("success", output="done")

    runtime = _runtime(stores, execute or default_execute, extensions=[extension])
    try:
        handle = await runtime.start(_request(conversation_id))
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
    tools: list[set[str]] = []

    async def execute(**kwargs):
        tools.append({tool.__name__ for tool in kwargs["capabilities"].tools})
        return ExecutionResult("success")

    extension = _Extension(RunAdditions(skills=(_skill(),), opening_events=(opening,)))
    result, seen = await _run_with(stores, "runner-opening", extension, execute)
    assert result.status == "success"
    assert "check_the_calendar" in tools[0]
    kinds = [event.payload.type for event in seen]
    assert kinds.index("error") < kinds.index("user_message")
    persisted = stores.files.load_events("runner-opening")
    assert next(event for event in persisted if event["type"] == "error")["model_text"] == "The calendar changed."


async def test_before_run_stops_the_run_with_stop_requested(stores) -> None:
    execute = AsyncMock(return_value=ExecutionResult("success"))
    result, seen = await _run_with(stores, "runner-stopped", _Extension(stop=True), execute)
    assert result.status == "stopped"
    execute.assert_not_awaited()
    assert not any(event.payload.type == "user_message" for event in seen)


async def test_after_run_gets_the_result_and_shutting_down(stores) -> None:
    extension = _Extension()
    await _run_with(stores, "runner-after", extension)
    assert extension.ended == [("success", False)]


async def test_extensions_apply_only_to_the_root_execution(stores) -> None:
    seen: list[tuple[str, set[str]]] = []

    async def execute(**kwargs):
        context = kwargs["context"]
        names = {tool.__name__ for tool in kwargs["capabilities"].tools}
        if context.parent_execution_id is not None:
            seen.append(("child", names))
            return ExecutionResult("success", output="child done")
        seen.append(("root", names))
        with context.bind(kwargs["capabilities"]):
            tools = {tool.__name__: tool for tool in kwargs["capabilities"].tools}
            await tools["spawn_agent"]("Check dates", "profile-1", "HELPER")
        return ExecutionResult("success")

    extension = _Extension(RunAdditions(skills=(_skill(),)))
    await _run_with(stores, "runner-root-only", extension, execute)
    found = dict(seen)
    assert "check_the_calendar" in found["root"]
    assert "check_the_calendar" not in found["child"]
    assert len(extension.ended) == 1


async def test_closing_events_publish_before_turn_end(stores) -> None:
    closing = AgentEvent(payload=ErrorPayload(type="error", message="Closed"))
    _, seen = await _run_with(stores, "runner-closing", _Extension(closing=(closing,)))
    kinds = [event.payload.type for event in seen]
    assert kinds[-2:] == ["error", "turn_end"]
    closed = seen[-2]
    assert closed.depth == 0 and closed.agent_name == "TEST"
    assert any(event["type"] == "error" and event["message"] == "Closed"
               for event in stores.files.load_events("runner-closing"))


async def test_root_run_restores_the_conversations_loaded_skills(stores) -> None:
    stores.skills.save(SkillRecord(id="calendar", name="Calendar"))
    stores.files.save_loaded_skills("runner-restore", frozenset({"calendar"}))
    loaded: list[frozenset[str]] = []

    async def execute(**kwargs):
        loaded.append(kwargs["capabilities"].loaded_skill_ids)
        return ExecutionResult("success")

    await _run(stores, "runner-restore", execute)
    assert loaded == [frozenset({"calendar"})]


async def test_skills_loaded_during_a_run_are_saved_to_the_conversation(stores) -> None:
    stores.skills.save(SkillRecord(id="calendar", name="Calendar"))

    async def execute(**kwargs):
        capabilities = kwargs["capabilities"]
        with kwargs["context"].bind(capabilities):
            tools = {tool.__name__: tool for tool in capabilities.tools}
            await tools["load_skill"]("Calendar")
        return ExecutionResult("success")

    await _run(stores, "runner-persist", execute)
    assert stores.files.load_loaded_skills("runner-persist") == {"calendar"}
