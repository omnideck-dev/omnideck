"""Security and lifecycle checks for Browser-profile HTTP routes."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from agents import AgentProfile, get_agent_profile, save_agent_profile
from browser import BrowserProfile, BrowserProfileSite

pytestmark = pytest.mark.unit

TAKEOVER = "/api/browser/conversations/conversation-1/save"


def _profile(profile_id: str = "work") -> BrowserProfile:
    return BrowserProfile(
        id=profile_id,
        name="Work",
        icon="bi-briefcase",
        created_at="2026-08-28T00:00:00+00:00",
        updated_at="2026-08-28T00:00:00+00:00",
    )


def _runtime(*, binding_profile_id: str | None = "work") -> MagicMock:
    runtime = MagicMock()
    runtime.close = AsyncMock()
    runtime.profiles = MagicMock()
    runtime.get_conversation_browser = AsyncMock(return_value=MagicMock())
    runtime.get_conversation_binding = AsyncMock(return_value=SimpleNamespace(
        agent_profile_id="agent-a",
        browser_profile_id=binding_profile_id,
        browser_access_enabled=binding_profile_id is not None,
    ))
    runtime.save_browser_to_existing = AsyncMock(return_value=_profile())
    runtime.save_browser_as_new = AsyncMock(return_value=_profile("new-profile"))
    runtime.save_user_browser_to_existing = AsyncMock(return_value=_profile("default"))
    runtime.preview_user_browser = AsyncMock(return_value=[BrowserProfileSite(domain="example.test", cookies=1)])
    runtime.agent_profiles_using_live_profile = AsyncMock(return_value=set())
    runtime.assign_profile_to_live_conversation = AsyncMock()
    runtime.user_browser_profile_id = None
    return runtime


@pytest.fixture
def runtime():
    return _runtime()


@pytest.fixture
async def client(start_server, runtime):
    return await start_server(browser_runtime=runtime)


async def test_request_validation_rejects_non_text_profile_name(client):
    assert (await client.post("/api/browser/session/save", json={"name": 42})).status == 400


async def test_load_browser_session_requires_an_explicit_profile_id(client):
    assert (await client.post("/api/browser/session/load", json={})).status == 400


async def test_empty_takeover_cannot_overwrite_an_existing_profile(start_server):
    runtime = _runtime(binding_profile_id="empty")
    client = await start_server(browser_runtime=runtime)
    response = await client.post(TAKEOVER, json={"profile_id": "default"})
    assert response.status == 409
    assert "loaded profile" in (await response.json())["error"]
    runtime.save_browser_to_existing.assert_not_awaited()


async def test_takeover_can_only_update_its_loaded_profile(client, runtime):
    response = await client.post(TAKEOVER, json={"profile_id": "personal"})
    assert response.status == 409
    runtime.save_browser_to_existing.assert_not_awaited()


async def test_takeover_updates_its_loaded_profile(client, runtime):
    browser = await runtime.get_conversation_browser("conversation-1")
    response = await client.post(TAKEOVER, json={"profile_id": "work"})
    assert response.status == 200
    runtime.save_browser_to_existing.assert_awaited_once_with(browser, "work")


async def test_new_takeover_snapshot_does_not_rebind_without_confirmation(client, runtime):
    save_agent_profile(AgentProfile(id="agent-a", name="Agent A", browser_profile_id="work"))
    response = await client.post(TAKEOVER, json={"name": "Snapshot", "assign_to_agent": False})
    assert response.status == 200
    assert (await response.json())["assigned_to_agent"] is False
    assert get_agent_profile("agent-a").browser_profile_id == "work"
    runtime.assign_profile_to_live_conversation.assert_not_awaited()


async def test_new_takeover_snapshot_rebinds_only_when_assigned(client, runtime):
    save_agent_profile(AgentProfile(id="agent-a", name="Agent A", browser_profile_id="work"))
    response = await client.post(TAKEOVER, json={"name": "Snapshot", "assign_to_agent": True})
    assert response.status == 200
    assert (await response.json())["assigned_to_agent"] is True
    assert get_agent_profile("agent-a").browser_profile_id == "new-profile"
    runtime.assign_profile_to_live_conversation.assert_awaited_once_with("conversation-1", "new-profile")


async def test_save_captures_current_user_browser_state_at_confirmation(client, runtime):
    response = await client.post("/api/browser/session/save", json={"profile_id": "default"})
    assert response.status == 200
    runtime.save_user_browser_to_existing.assert_awaited_once_with("default")


async def test_preview_returns_loaded_profile_and_site_summary(client, runtime):
    runtime.user_browser_profile_id = "work"
    response = await client.get("/api/browser/session/preview")
    assert response.status == 200
    assert await response.json() == {
        "browser_profile_id": "work",
        "sites": [{"domain": "example.test", "cookies": 1, "local_storage": False, "indexed_db": False}],
    }


async def test_remove_sites_requires_a_non_empty_domain_list(client):
    assert (await client.delete("/api/browser/profiles/work/sites", json={"domains": []})).status == 400


async def test_remove_sites_updates_the_saved_profile(client, runtime):
    runtime.profiles.remove_domains.return_value = _profile()
    response = await client.delete("/api/browser/profiles/work/sites", json={"domains": ["example.test", "auth.example.test"]})
    assert response.status == 200
    runtime.profiles.remove_domains.assert_called_once_with("work", ["example.test", "auth.example.test"])


async def test_clear_state_updates_the_saved_profile(client, runtime):
    runtime.profiles.clear_state.return_value = _profile()
    response = await client.delete("/api/browser/profiles/work/state")
    assert response.status == 200
    runtime.profiles.clear_state.assert_called_once_with("work")


async def test_delete_rejects_profile_loaded_in_user_browser(client, runtime):
    runtime.user_browser_profile_id = "work"
    response = await client.delete("/api/browser/profiles/work")
    assert response.status == 409
    assert await response.json() == {
        "error": "This browser profile is in use",
        "usage": {"loaded_in_browser": True, "agents": []},
    }
    runtime.profiles.delete.assert_not_called()


async def test_delete_rejects_assigned_or_live_agent_profiles(client, runtime):
    runtime.agent_profiles_using_live_profile.return_value = {"live-agent"}
    save_agent_profile(AgentProfile(id="assigned-agent", name="Recruiting", browser_profile_id="work"))
    save_agent_profile(AgentProfile(id="live-agent", name="Research", browser_profile_id="default", enabled=False))
    response = await client.delete("/api/browser/profiles/work")
    assert response.status == 409
    assert (await response.json())["usage"] == {"loaded_in_browser": False, "agents": ["Recruiting", "Research"]}
    runtime.profiles.delete.assert_not_called()


async def test_delete_succeeds_after_profile_is_no_longer_in_use(client, runtime):
    response = await client.delete("/api/browser/profiles/work")
    assert response.status == 204
    runtime.profiles.delete.assert_called_once_with("work")
