"""The goal run extension: goal tools per run, opening events and the closing divider."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from events import APP_TEXT_PREFIX
from agent_core import AgentExecutor, ExecutionResult
from llm import ChatMessage, ChatResponse, TokenUsage, ToolCall, ToolCallFunction
from conversations import ConversationHistory
from agent_runtime import AgentFactory, AgentRunner, AgentRunRequest, AgentRuntime
from agents import AgentProfile, AgentProfileStore
from settings import SettingsFile
from skills import SkillStore
from tools import MemoryStore
from goals import GoalRunExtension, GoalStep, GoalStore, GoalWorkSource

from tests.no_browser import NoBrowser
from tests.unit.goals.support import choose, claim_wake, completed, conversation_files, failed, make_runtime

GOAL_TOOLS = {"read_goal", "read_goal_history", "update_goal", "update_goal_questions", "choose_next_action"}


PROVIDER: dict[str, MagicMock] = {}


@pytest.fixture(autouse=True)
def _profile_and_provider(tmp_path):
    AgentProfileStore(tmp_path / "agent_profiles").save(AgentProfile(id="profile-1", name="Test", provider="ollama", model="test-model",
                                    system_prompt="test", skills=[]))
    PROVIDER["current"] = MagicMock()
    yield
    PROVIDER.clear()


@pytest.fixture
def store(tmp_path) -> GoalStore:
    return GoalStore(tmp_path / "goals")


class Script:
    """A provider that answers each model call from a list and records what it was sent."""

    def __init__(self, monkeypatch, *steps):
        self.steps = list(steps)
        self.calls: list[list[dict]] = []
        provider = MagicMock()
        provider.chat_stream = self.chat_stream
        PROVIDER["current"] = provider

    def add(self, *steps):
        self.steps.extend(steps)

    async def chat_stream(self, **kwargs):
        self.calls.append(kwargs["messages"])
        step = self.steps.pop(0)
        if isinstance(step, str):
            yield ChatResponse(message=ChatMessage(content=step), usage=TokenUsage(completion_tokens=1))
            return
        name, arguments = step
        yield ChatResponse(message=ChatMessage(tool_calls=[ToolCall(
            id=f"call-{len(self.calls)}", function=ToolCallFunction(name=name, arguments=arguments),
        )]), usage=TokenUsage(completion_tokens=1))


async def no_tool_categories(_connections):
    return {}


def runtime_for(tmp_path, store, enabled=lambda: True, execute=None) -> AgentRuntime:
    factory = AgentFactory(
        profiles=AgentProfileStore(tmp_path / "agent_profiles"),
        skills=SkillStore(tmp_path / "skills"),
        tool_categories=no_tool_categories,
        base_tools=[],
        memory=MemoryStore(tmp_path / "memory.json"),
        get_provider=lambda _provider: PROVIDER["current"],
    )
    runner = AgentRunner(
        factory=factory, conversation_files=conversation_files(tmp_path), settings=SettingsFile(tmp_path),
        browser_runtime=NoBrowser(), container_home=tmp_path / "vc", max_parallel_tools=1,
        executor=AgentExecutor if execute is None else lambda: SimpleNamespace(execute=execute),
    )
    return make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=enabled)])


async def chat(runtime: AgentRuntime, conversation_id: str, message: str = "How is it going?"):
    handle = await runtime.start(AgentRunRequest(conversation_id, message, None, "profile-1"))
    return await handle.wait()


async def wake(runtime: AgentRuntime, store: GoalStore, goal):
    """Start the goal's due wake the way the scheduler does and wait for its run."""
    runtime.conversations.files.save_conversation_profile(goal.conversation_id, "profile-1")
    source = GoalWorkSource(store, runtime, enabled=lambda: True)
    (work,) = [item for item in source.pending(datetime.now(timezone.utc)) if item.target == goal.conversation_id]
    return await (await work.dispatch())


def goal_events(tmp_path, conversation_id: str) -> list[dict]:
    return [event for event in conversation_files(tmp_path).load_events(conversation_id) if event["type"] == "goal"]


async def tools_for_chat_turn(tmp_path, store, conversation_id, enabled=lambda: True) -> set[str]:
    seen: list[set[str]] = []

    async def execute(**kwargs):
        seen.append({tool.__name__ for tool in kwargs["capabilities"].tools})
        return ExecutionResult("success", output="Here is where things stand.")

    runtime = runtime_for(tmp_path, store, enabled, execute=execute)
    try:
        assert (await chat(runtime, conversation_id)).status == "success"
    finally:
        await runtime.close()
    return seen[0]


async def test_goal_tools_and_fresh_state_belong_only_to_owning_root(tmp_path, store):
    goal = store.create("runner-goal-tools", "Organize household appointments")
    seen = []

    async def execute(**kwargs):
        context = kwargs["context"]
        tools = {tool.__name__: tool for tool in kwargs["capabilities"].tools}
        if context.parent_execution_id is not None:
            seen.append(("child", set(tools)))
            return ExecutionResult("success", output="Found available times")
        with context.bind(kwargs["capabilities"]):
            assert json.loads(await tools["read_goal"]())["objective"] == "Organize household appointments"
            assert await tools["update_goal"](summary="Confirmed clinic opening times") == "Saved."
            assert json.loads(await tools["read_goal"]())["summary"] == "Confirmed clinic opening times"
            await tools["spawn_agent"]("Find available times", "profile-1", "HELPER")
            result = await tools["choose_next_action"](
                action="complete", note="Booked both appointments.", outcome="Appointments arranged",
            )
        assert json.loads(result) == {"action": "complete", "outcome": "Appointments arranged"}
        seen.append(("root", set(tools)))
        return ExecutionResult("success", output="Appointments arranged")

    runtime = runtime_for(tmp_path, store, execute=execute)
    try:
        handle = await runtime.start(AgentRunRequest(goal.conversation_id, "hello", None, "profile-1"))
        assert (await handle.wait()).status == "success"
        found = dict(seen)
        assert not GOAL_TOOLS & found["child"]
        assert GOAL_TOOLS <= found["root"]
        saved = store.get(goal.id)
        assert saved.next.kind == "done"
        assert saved.claim is None and saved.last_run_id == handle.run_id
    finally:
        await runtime.close()


async def test_chat_turn_on_paused_goal_gets_all_goal_tools(tmp_path, store):
    goal = store.create("runner-paused-goal", "Arrange appointments")
    store.pause(goal.id)
    assert GOAL_TOOLS <= await tools_for_chat_turn(tmp_path, store, goal.conversation_id)
    saved = store.get(goal.id)
    assert saved.paused and saved.next == goal.next and saved.claim is None


async def test_chat_turn_on_error_goal_gets_all_goal_tools(tmp_path, store):
    goal = failed(store, store.create("runner-error-goal", "Arrange appointments"))
    assert GOAL_TOOLS <= await tools_for_chat_turn(tmp_path, store, goal.conversation_id)
    assert store.get(goal.id).next == goal.next


async def test_chat_turn_on_done_goal_gets_only_read_tools(tmp_path, store):
    done = completed(store, store.create("runner-done-goal", "Arrange appointments"))
    tools = await tools_for_chat_turn(tmp_path, store, done.conversation_id)
    assert tools & GOAL_TOOLS == {"read_goal", "read_goal_history"}
    assert store.get(done.id).next == done.next


async def test_chat_turn_gets_no_goal_tools_while_goals_are_off(tmp_path, store):
    goal = store.create("runner-goals-off", "Arrange appointments")
    tools = await tools_for_chat_turn(tmp_path, store, goal.conversation_id, enabled=lambda: False)
    assert not tools & GOAL_TOOLS
    assert store.get(goal.id) == goal


async def test_wake_run_is_stopped_while_goals_are_off(tmp_path, store):
    goal = store.create("runner-wake-off", "Arrange appointments")
    execute = AsyncMock(return_value=ExecutionResult("success"))
    runtime = runtime_for(tmp_path, store, enabled=lambda: False, execute=execute)
    try:
        assert (await wake(runtime, store, goal)).status == "stopped"
        execute.assert_not_awaited()
    finally:
        await runtime.close()


async def test_wakeup_event_carries_model_text(tmp_path, monkeypatch, store):
    goal = store.create("runner-wakeup", "Plan a household move")
    store.update(goal.id, goal.revision, plan=[GoalStep(id="list", title="Make the moving list", status="in_progress")])
    script = Script(monkeypatch, "Created a moving checklist")
    runtime = runtime_for(tmp_path, store)
    try:
        assert (await wake(runtime, store, goal)).status == "success"
    finally:
        await runtime.close()
    persisted = conversation_files(tmp_path).load_events(goal.conversation_id)
    assert "user_message" not in [event["type"] for event in persisted]
    wakeup = next(event for event in persisted if event["type"] == "goal")
    assert wakeup["data"]["kind"] == "wakeup"
    assert wakeup["model_text"] == "A goal run started. Read the goal."
    assert script.calls[0] == [
        script.calls[0][0], {"role": "user", "content": f"{APP_TEXT_PREFIX}\nA goal run started. Read the goal."},
    ]
    assert "Make the moving list" not in str(script.calls[0])
    history = ConversationHistory(conversation_id=goal.conversation_id)
    history.seed_events(persisted)
    assert history.non_system_messages[0]["content"].startswith(APP_TEXT_PREFIX)


async def test_edit_with_no_run_going_opens_the_next_run_before_the_typed_message(tmp_path, monkeypatch, store):
    goal = store.create("edit-chat", "Plan the reunion")
    script = Script(monkeypatch, "Started.", "Here is what is left.")
    runtime = runtime_for(tmp_path, store)
    try:
        await chat(runtime, goal.conversation_id, "Start planning")
        current = store.get(goal.id)
        store.update(goal.id, current.revision, plan=[GoalStep(id="dj", title="Book a DJ")])
        assert [event["data"]["kind"] for event in goal_events(tmp_path, goal.conversation_id)] == []
        await chat(runtime, goal.conversation_id, "What's left?")
    finally:
        await runtime.close()
    assert [event["data"]["kind"] for event in goal_events(tmp_path, goal.conversation_id)] == ["edited"]
    assert script.calls[1][-2:] == [
        {"role": "user", "content": f"{APP_TEXT_PREFIX}\nThe user edited the goal. Read it before relying on your earlier copy."},
        {"role": "user", "content": "What's left?"},
    ]


async def test_two_edits_give_one_event_and_it_is_not_repeated(tmp_path, monkeypatch, store):
    goal = store.create("edit-twice", "Plan the reunion")
    Script(monkeypatch, "Started.", "Noted.", "Still noted.")
    runtime = runtime_for(tmp_path, store)
    try:
        await chat(runtime, goal.conversation_id, "Start planning")
        current = store.update(goal.id, store.get(goal.id).revision, summary="Budget is $500.")
        store.update(goal.id, current.revision, objective="Plan the summer reunion")
        await chat(runtime, goal.conversation_id, "Anything new?")
        await chat(runtime, goal.conversation_id, "And now?")
    finally:
        await runtime.close()
    assert [event["data"]["kind"] for event in goal_events(tmp_path, goal.conversation_id)] == ["edited"]


async def test_run_with_no_user_edits_has_no_edited_event(tmp_path, monkeypatch, store):
    goal = store.create("edit-none", "Plan the reunion")
    Script(monkeypatch, "Started.", "Nothing changed.")
    runtime = runtime_for(tmp_path, store)
    try:
        await chat(runtime, goal.conversation_id, "Start planning")
        await chat(runtime, goal.conversation_id, "Anything new?")
    finally:
        await runtime.close()
    assert goal_events(tmp_path, goal.conversation_id) == []


async def test_new_goal_is_not_an_edit_but_a_later_user_edit_is(tmp_path, monkeypatch, store):
    first = completed(store, store.create("second-goal", "Plan the reunion"))
    Script(monkeypatch, "Planned.", "Second goal underway.", "Read the change.")
    runtime = runtime_for(tmp_path, store)
    try:
        await chat(runtime, first.conversation_id, "Thanks")
        second = store.create("second-goal", "Plan the holiday party")
        await wake(runtime, store, second)
        assert [event["data"]["kind"] for event in goal_events(tmp_path, "second-goal")] == ["wakeup", "waiting"]
        store.pause(second.id)
        store.update(second.id, store.get(second.id).revision, plan=[GoalStep(id="venue", title="Pick a venue")])
        await chat(runtime, first.conversation_id, "I added a step")
    finally:
        await runtime.close()
    assert [event["data"]["kind"] for event in goal_events(tmp_path, "second-goal")] == ["wakeup", "waiting", "edited"]


async def test_running_agent_write_after_a_user_edit_is_refused(tmp_path, store):
    goal = store.create("edit-mid-run", "Plan the reunion")
    refused = []

    async def execute(**kwargs):
        tools = {tool.__name__: tool for tool in kwargs["capabilities"].tools}
        await tools["read_goal"]()
        store.pause(goal.id)
        store.update(goal.id, store.get(goal.id).revision, summary="The user changed this.")
        refused.append(await tools["update_goal"](summary="From the agent"))
        return ExecutionResult("success")

    runtime = runtime_for(tmp_path, store, execute=execute)
    try:
        await chat(runtime, goal.conversation_id, "Keep going")
    finally:
        await runtime.close()
    assert refused[0].startswith("Error:")
    assert store.get(goal.id).summary == "The user changed this."


async def test_schedule_then_reply_gives_one_divider_after_the_reply(tmp_path, monkeypatch, store):
    goal = store.create("divider-schedule", "Plan the reunion")
    store.update(goal.id, goal.revision, plan=[GoalStep(id="call", title="Call the parks office", status="in_progress")])
    later = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    Script(monkeypatch, ("read_goal", {}),
           ("choose_next_action", {"action": "continue", "note": "Thinking."}),
           ("choose_next_action", {"action": "schedule", "at": later, "note": "Calling back tomorrow."}),
           "I will call the parks office tomorrow.")
    runtime = runtime_for(tmp_path, store)
    try:
        await wake(runtime, store, goal)
    finally:
        await runtime.close()
    persisted = conversation_files(tmp_path).load_events(goal.conversation_id)
    dividers = [event for event in persisted if event["type"] == "goal" and event["data"]["kind"] != "wakeup"]
    assert [event["data"]["kind"] for event in dividers] == ["scheduled"]
    reply = max(index for index, event in enumerate(persisted) if event["type"] == "iteration")
    assert persisted.index(dividers[0]) > reply


async def test_completing_the_goal_gives_a_completed_divider(tmp_path, monkeypatch, store):
    goal = store.create("divider-complete", "Plan the reunion")
    store.update(goal.id, goal.revision, plan=[GoalStep(id="call", title="Call the parks office", status="in_progress")])
    Script(monkeypatch, ("read_goal", {}),
           ("choose_next_action", {"action": "complete", "note": "Booked it.", "outcome": "Pavilion booked for June 14."}),
           "The pavilion is booked.")
    runtime = runtime_for(tmp_path, store)
    try:
        await wake(runtime, store, goal)
    finally:
        await runtime.close()
    assert [event["data"]["kind"] for event in goal_events(tmp_path, goal.conversation_id)] == ["wakeup", "completed"]


async def test_chat_turn_that_changes_nothing_gets_no_divider(tmp_path, monkeypatch, store):
    goal = store.create("divider-none", "Plan the reunion")
    store.update(goal.id, goal.revision, plan=[GoalStep(id="call", title="Call", status="in_progress")])
    later = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    claim_wake(store, goal)
    choose(store, goal, action="schedule", at=later)
    store.finish_run(goal.id, "claim", "run-0", "success")
    Script(monkeypatch, "It is scheduled for tomorrow.")
    runtime = runtime_for(tmp_path, store)
    try:
        await chat(runtime, goal.conversation_id)
    finally:
        await runtime.close()
    assert goal_events(tmp_path, goal.conversation_id) == []


async def test_failed_run_gets_an_error_divider_and_goal_tools_publish_none(tmp_path, store):
    goal = store.create("divider-error", "Plan the reunion")
    store.update(goal.id, goal.revision, plan=[GoalStep(id="call", title="Call", status="in_progress")])

    async def execute(**kwargs):
        tools = {tool.__name__: tool for tool in kwargs["capabilities"].tools}
        await tools["read_goal"]()
        await tools["update_goal"](summary="Tried the parks office.")
        raise RuntimeError("Provider unavailable")

    runtime = runtime_for(tmp_path, store, execute=execute)
    try:
        assert (await wake(runtime, store, goal)).status == "error"
    finally:
        await runtime.close()
    assert [event["data"]["kind"] for event in goal_events(tmp_path, goal.conversation_id)] == ["wakeup", "error"]
    assert store.get(goal.id).next.kind == "error"
