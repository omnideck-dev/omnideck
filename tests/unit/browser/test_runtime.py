from unittest.mock import AsyncMock, MagicMock

import pytest

from agent_core import AgentCapabilities, ExecutionContext
from events import ExecutionControl
from browser import EMPTY_BROWSER_PROFILE_ID, BrowserRuntime, BrowserSessionPool


def _execution(
    *,
    conversation_id: str = "one",
    execution_id: str = "root",
    ancestors: tuple[tuple[str, str | None], ...] = (),
):
    context = ExecutionContext(
        execution_id=execution_id,
        conversation_id=conversation_id,
        run_id="run",
        event_sink=MagicMock(),
        control=ExecutionControl(),
        ancestors=ancestors,
    )
    return context.bind("agent", AgentCapabilities([]))


@pytest.fixture
def root_execution():
    with _execution():
        yield


def _runtime():
    profiles = MagicMock()
    sessions = AsyncMock(spec=BrowserSessionPool)
    return BrowserRuntime(profiles, sessions), profiles, sessions


async def test_root_agent_key_is_scoped_to_conversation():
    runtime, _profiles, sessions = _runtime()

    with _execution(conversation_id="conversation-1"):
        await runtime.prepare_current_agent_browser(agent_profile_id="agent", browser_profile_id=None)

    sessions.prepare.assert_awaited_once_with("conversation:conversation-1", None)


async def test_subagent_key_is_scoped_to_runtime_agent():
    runtime, _profiles, sessions = _runtime()

    with _execution(conversation_id="conversation-1", execution_id="root.child.2", ancestors=(("root", "agent"),)):
        await runtime.prepare_current_agent_browser(agent_profile_id="agent", browser_profile_id=None)

    sessions.prepare.assert_awaited_once_with("root.child.2", None)


async def test_agent_key_requires_an_active_execution():
    runtime, _profiles, _sessions = _runtime()

    with pytest.raises(RuntimeError, match="outside an agent execution"):
        await runtime.prepare_current_agent_browser(agent_profile_id="agent", browser_profile_id=None)


async def test_saved_profile_is_validated_but_loaded_lazily(root_execution):
    runtime, profiles, sessions = _runtime()
    profiles.load_state.return_value = {"cookies": [], "origins": []}

    binding = await runtime.prepare_current_agent_browser(
        agent_profile_id="agent",
        browser_profile_id="work",
    )

    profiles.get.assert_called_once_with("work")
    profiles.load_state.assert_not_called()
    assert binding.browser_profile_id == "work"
    loader = sessions.prepare.await_args.args[1]
    assert await loader() == {"cookies": [], "origins": []}
    profiles.load_state.assert_called_once_with("work")


async def test_unavailable_profile_falls_back_to_empty(root_execution):
    runtime, profiles, sessions = _runtime()
    profiles.get.side_effect = KeyError("missing")

    binding = await runtime.prepare_current_agent_browser(
        agent_profile_id="agent",
        browser_profile_id="missing",
    )

    assert binding.browser_profile_id == EMPTY_BROWSER_PROFILE_ID
    sessions.prepare.assert_awaited_once_with("conversation:one", None)
    profiles.load_state.assert_not_called()


async def test_get_agent_browser_requires_prepared_access(root_execution):
    runtime, _profiles, sessions = _runtime()

    with pytest.raises(RuntimeError, match="was not prepared"):
        await runtime.get_current_agent_browser()

    await runtime.prepare_current_agent_browser(
        agent_profile_id="agent",
        browser_profile_id=None,
    )
    with pytest.raises(RuntimeError, match="disabled"):
        await runtime.get_current_agent_browser()

    sessions.get_or_create.assert_not_awaited()


async def test_same_binding_reuses_live_session(root_execution):
    runtime, _profiles, sessions = _runtime()

    await runtime.prepare_current_agent_browser(
        agent_profile_id="agent-a",
        browser_profile_id=EMPTY_BROWSER_PROFILE_ID,
    )
    await runtime.prepare_current_agent_browser(
        agent_profile_id="agent-a",
        browser_profile_id=EMPTY_BROWSER_PROFILE_ID,
    )

    sessions.release.assert_not_awaited()


async def test_switching_agents_releases_even_when_both_use_empty(root_execution):
    runtime, _profiles, sessions = _runtime()
    await runtime.prepare_current_agent_browser(
        agent_profile_id="agent-a",
        browser_profile_id=EMPTY_BROWSER_PROFILE_ID,
    )

    binding = await runtime.prepare_current_agent_browser(
        agent_profile_id="agent-b",
        browser_profile_id=EMPTY_BROWSER_PROFILE_ID,
    )

    sessions.release.assert_awaited_once_with("conversation:one")
    assert binding.agent_profile_id == "agent-b"


async def test_saving_new_snapshot_does_not_rebind_live_agent(root_execution):
    runtime, profiles, _sessions = _runtime()
    browser = AsyncMock()
    browser.capture_storage_state.return_value = {"cookies": [], "origins": []}
    profiles.create.return_value = MagicMock(id="new-profile")
    await runtime.prepare_current_agent_browser(
        agent_profile_id="agent",
        browser_profile_id="work",
    )

    await runtime.save_browser_as_new(browser, name="Copy", icon="bi-globe2")

    binding = await runtime.get_conversation_binding("one")
    assert binding is not None
    assert binding.browser_profile_id == "work"


async def test_explicit_assignment_rebinds_unchanged_live_session(root_execution):
    runtime, _profiles, sessions = _runtime()
    await runtime.prepare_current_agent_browser(
        agent_profile_id="agent",
        browser_profile_id="work",
    )

    await runtime.assign_profile_to_live_conversation("one", "new-profile")

    binding = await runtime.get_conversation_binding("one")
    assert binding is not None
    assert binding.browser_profile_id == "new-profile"
    sessions.release.assert_not_awaited()


async def test_live_profile_usage_includes_root_and_subagent_sessions(root_execution):
    runtime, _profiles, sessions = _runtime()
    sessions.get.return_value = object()
    await runtime.prepare_current_agent_browser(
        agent_profile_id="root-agent",
        browser_profile_id="work",
    )
    with _execution(execution_id="root.child.1", ancestors=(("root", "agent"),)):
        await runtime.prepare_current_agent_browser(
            agent_profile_id="child-agent",
            browser_profile_id="work",
        )

    assert await runtime.agent_profiles_using_live_profile("work") == {
        "root-agent",
        "child-agent",
    }


async def test_profile_usage_excludes_prepared_but_unopened_sessions(root_execution):
    runtime, _profiles, sessions = _runtime()
    await runtime.prepare_current_agent_browser(
        agent_profile_id="agent",
        browser_profile_id="work",
    )
    sessions.get.return_value = None

    assert await runtime.agent_profiles_using_live_profile("work") == set()
