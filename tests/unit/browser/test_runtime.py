from contextlib import AsyncExitStack
from unittest.mock import AsyncMock, MagicMock

import pytest

from browser import EMPTY_BROWSER_PROFILE_ID, BrowserRuntime, BrowserSessionPool


def _runtime():
    profiles = MagicMock()
    sessions = AsyncMock(spec=BrowserSessionPool)
    return BrowserRuntime(profiles, sessions), profiles, sessions


def _execution(
    runtime: BrowserRuntime,
    resources: AsyncExitStack,
    *,
    agent_profile_id: str = "agent",
    browser_profile_id: str | None = None,
    conversation_id: str = "one",
    execution_id: str = "root",
    parent_execution_id: str | None = None,
):
    return runtime.execution(
        conversation_id=conversation_id, execution_id=execution_id, parent_execution_id=parent_execution_id,
        execution_resources=resources, conversation_resources=resources,
        agent_profile_id=agent_profile_id, browser_profile_id=browser_profile_id,
    )


async def test_root_agent_key_is_scoped_to_conversation():
    runtime, _profiles, sessions = _runtime()

    async with _execution(runtime, AsyncExitStack(), conversation_id="conversation-1"):
        pass

    sessions.prepare.assert_awaited_once_with("conversation:conversation-1", None)


async def test_subagent_key_is_scoped_to_its_execution():
    runtime, _profiles, sessions = _runtime()

    async with _execution(runtime, AsyncExitStack(), execution_id="root.child.2", parent_execution_id="root"):
        pass

    sessions.prepare.assert_awaited_once_with("root.child.2", None)


async def test_current_browser_requires_an_active_execution():
    runtime, _profiles, _sessions = _runtime()

    with pytest.raises(RuntimeError, match="outside a prepared agent execution"):
        await runtime.current_browser()


async def test_saved_profile_is_validated_but_loaded_lazily():
    runtime, profiles, sessions = _runtime()
    profiles.load_state.return_value = {"cookies": [], "origins": []}

    async with _execution(runtime, AsyncExitStack(), browser_profile_id="work"):
        pass

    profiles.get.assert_called_once_with("work")
    profiles.load_state.assert_not_called()
    binding = await runtime.get_conversation_binding("one")
    assert binding is not None and binding.browser_profile_id == "work"
    loader = sessions.prepare.await_args.args[1]
    assert await loader() == {"cookies": [], "origins": []}
    profiles.load_state.assert_called_once_with("work")


async def test_unavailable_profile_falls_back_to_empty():
    runtime, profiles, sessions = _runtime()
    profiles.get.side_effect = KeyError("missing")

    async with _execution(runtime, AsyncExitStack(), browser_profile_id="missing"):
        pass

    binding = await runtime.get_conversation_binding("one")
    assert binding is not None and binding.browser_profile_id == EMPTY_BROWSER_PROFILE_ID
    sessions.prepare.assert_awaited_once_with("conversation:one", None)
    profiles.load_state.assert_not_called()


async def test_current_browser_requires_browser_access():
    runtime, _profiles, sessions = _runtime()

    async with _execution(runtime, AsyncExitStack(), browser_profile_id=None):
        with pytest.raises(RuntimeError, match="disabled"):
            await runtime.current_browser()

    sessions.get_or_create.assert_not_awaited()


async def test_current_browser_returns_the_execution_session():
    runtime, _profiles, sessions = _runtime()
    sessions.get_or_create.return_value = "root-browser"

    async with _execution(runtime, AsyncExitStack(), browser_profile_id=EMPTY_BROWSER_PROFILE_ID):
        assert await runtime.current_browser() == "root-browser"

    sessions.get_or_create.assert_awaited_once_with("conversation:one")


async def test_same_binding_reuses_live_session():
    runtime, _profiles, sessions = _runtime()
    resources = AsyncExitStack()

    async with _execution(runtime, resources, agent_profile_id="agent-a", browser_profile_id=EMPTY_BROWSER_PROFILE_ID):
        pass
    async with _execution(runtime, resources, agent_profile_id="agent-a", browser_profile_id=EMPTY_BROWSER_PROFILE_ID):
        pass

    sessions.release.assert_not_awaited()


async def test_switching_agents_releases_even_when_both_use_empty():
    runtime, _profiles, sessions = _runtime()
    resources = AsyncExitStack()

    async with _execution(runtime, resources, agent_profile_id="agent-a", browser_profile_id=EMPTY_BROWSER_PROFILE_ID):
        pass
    async with _execution(runtime, resources, agent_profile_id="agent-b", browser_profile_id=EMPTY_BROWSER_PROFILE_ID):
        pass

    sessions.release.assert_awaited_once_with("conversation:one")
    binding = await runtime.get_conversation_binding("one")
    assert binding is not None and binding.agent_profile_id == "agent-b"


async def test_saving_new_snapshot_does_not_rebind_live_agent():
    runtime, profiles, _sessions = _runtime()
    browser = AsyncMock()
    browser.capture_storage_state.return_value = {"cookies": [], "origins": []}
    profiles.create.return_value = MagicMock(id="new-profile")
    async with _execution(runtime, AsyncExitStack(), browser_profile_id="work"):
        pass

    await runtime.save_browser_as_new(browser, name="Copy", icon="bi-globe2")

    binding = await runtime.get_conversation_binding("one")
    assert binding is not None
    assert binding.browser_profile_id == "work"


async def test_explicit_assignment_rebinds_unchanged_live_session():
    runtime, _profiles, sessions = _runtime()
    async with _execution(runtime, AsyncExitStack(), browser_profile_id="work"):
        pass

    await runtime.assign_profile_to_live_conversation("one", "new-profile")

    binding = await runtime.get_conversation_binding("one")
    assert binding is not None
    assert binding.browser_profile_id == "new-profile"
    sessions.release.assert_not_awaited()


async def test_live_profile_usage_includes_root_and_subagent_sessions():
    runtime, _profiles, sessions = _runtime()
    sessions.get.return_value = object()
    resources = AsyncExitStack()
    async with _execution(runtime, resources, agent_profile_id="root-agent", browser_profile_id="work"):
        async with _execution(
            runtime, AsyncExitStack(), agent_profile_id="child-agent", browser_profile_id="work",
            execution_id="root.child.1", parent_execution_id="root",
        ):
            pass

    assert await runtime.agent_profiles_using_live_profile("work") == {
        "root-agent",
        "child-agent",
    }


async def test_profile_usage_excludes_prepared_but_unopened_sessions():
    runtime, _profiles, sessions = _runtime()
    async with _execution(runtime, AsyncExitStack(), browser_profile_id="work"):
        pass
    sessions.get.return_value = None

    assert await runtime.agent_profiles_using_live_profile("work") == set()
