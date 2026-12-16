"""Security and lifecycle checks for Browser-profile HTTP routes.

The real Browser runtime runs over a fake Playwright driver. Saved profiles are
checked on disk, and live Browser bindings through the takeover preview.
"""

import pytest

from agents import AgentProfile
from browser import BrowserProfileStore
from tests.fake_api import FakeApi
from tests.e2e._protocol import call_tool, say
from tests.unit.server.fake_playwright import install_fake_playwright
from tests.provider_clients import provider_client
from tests.unit.server.support import StubProviders

pytestmark = pytest.mark.unit

CONVERSATION = "conversation-1"
TAKEOVER = f"/api/browser/conversations/{CONVERSATION}/save"
TAKEOVER_PREVIEW = f"/api/browser/conversations/{CONVERSATION}/preview"
EMPTY_STATE = {"cookies": [], "origins": []}


def _cookie(domain: str) -> dict:
    return {"name": "sid", "value": "1", "domain": domain, "path": "/"}


def _state(*domains: str) -> dict:
    return {"cookies": [_cookie(domain) for domain in domains], "origins": []}


@pytest.fixture
def playwright(monkeypatch):
    return install_fake_playwright(monkeypatch)


@pytest.fixture
def browser_profiles(tmp_path) -> BrowserProfileStore:
    return BrowserProfileStore(tmp_path / "browser" / "profiles")


@pytest.fixture
def work(browser_profiles):
    return browser_profiles.create(name="Work", icon="bi-briefcase", storage_state=_state("work.test"))


@pytest.fixture
async def client(start_server, playwright):
    return await start_server(providers=StubProviders(client_for=lambda _name: provider_client(FakeApi())))


async def _open_agent_browser(client, profiles, settings, *, browser_profile_id: str, agent_id: str = "agent-a",
                              agent_name: str = "Agent A") -> None:
    """Run one agent turn that opens the conversation's Browser, then leave it live."""
    profiles.save(AgentProfile(
        id=agent_id, name=agent_name, provider="fake", model="fake-model", browser_profile_id=browser_profile_id,
    ))
    settings.save({"default_agent": agent_id})
    response = await client.post("/api/chat", json={
        "conversation_id": CONVERSATION, "profile_id": agent_id,
        "message": call_tool("close_tab", tab="1") + say("ready"),
    })
    assert response.status == 200
    assert "ready" in await response.text()


async def _live_binding(client) -> str | None:
    response = await client.get(TAKEOVER_PREVIEW)
    assert response.status == 200
    return (await response.json())["browser_profile_id"]


async def test_request_validation_rejects_non_text_profile_name(client):
    assert (await client.post("/api/browser/session/save", json={"name": 42})).status == 400


async def test_load_browser_session_requires_an_explicit_profile_id(client):
    assert (await client.post("/api/browser/session/load", json={})).status == 400


async def test_empty_takeover_cannot_overwrite_an_existing_profile(client, playwright, profiles, settings,
                                                                   browser_profiles):
    await _open_agent_browser(client, profiles, settings, browser_profile_id="empty")
    playwright.contexts[-1].state = _state("agent.test")
    response = await client.post(TAKEOVER, json={"profile_id": "default"})
    assert response.status == 409
    assert "loaded profile" in (await response.json())["error"]
    assert browser_profiles.load_state("default") == EMPTY_STATE


async def test_takeover_can_only_update_its_loaded_profile(client, playwright, profiles, settings, browser_profiles,
                                                           work):
    personal = browser_profiles.create(name="Personal", icon="bi-person", storage_state=EMPTY_STATE)
    await _open_agent_browser(client, profiles, settings, browser_profile_id=work.id)
    playwright.contexts[-1].state = _state("agent.test")
    response = await client.post(TAKEOVER, json={"profile_id": personal.id})
    assert response.status == 409
    assert browser_profiles.load_state(personal.id) == EMPTY_STATE
    assert browser_profiles.load_state(work.id) == _state("work.test")


async def test_takeover_updates_its_loaded_profile(client, playwright, profiles, settings, browser_profiles, work):
    await _open_agent_browser(client, profiles, settings, browser_profile_id=work.id)
    (agent_context,) = playwright.contexts
    assert agent_context.options["storage_state"] == _state("work.test")
    agent_context.state = _state("work.test", "agent.test")
    response = await client.post(TAKEOVER, json={"profile_id": work.id})
    assert response.status == 200
    assert browser_profiles.load_state(work.id) == _state("work.test", "agent.test")


async def test_new_takeover_snapshot_does_not_rebind_without_confirmation(client, playwright, profiles, settings,
                                                                          browser_profiles, work):
    await _open_agent_browser(client, profiles, settings, browser_profile_id=work.id)
    playwright.contexts[-1].state = _state("agent.test")
    response = await client.post(TAKEOVER, json={"name": "Snapshot", "assign_to_agent": False})
    assert response.status == 200
    body = await response.json()
    assert body["assigned_to_agent"] is False
    assert browser_profiles.load_state(body["profile"]["id"]) == _state("agent.test")
    assert profiles.get("agent-a").browser_profile_id == work.id
    assert await _live_binding(client) == work.id


async def test_new_takeover_snapshot_rebinds_only_when_assigned(client, profiles, settings, work):
    await _open_agent_browser(client, profiles, settings, browser_profile_id=work.id)
    response = await client.post(TAKEOVER, json={"name": "Snapshot", "assign_to_agent": True})
    assert response.status == 200
    body = await response.json()
    assert body["assigned_to_agent"] is True
    snapshot_id = body["profile"]["id"]
    assert snapshot_id != work.id
    assert profiles.get("agent-a").browser_profile_id == snapshot_id
    assert await _live_binding(client) == snapshot_id


async def test_save_captures_current_user_browser_state_at_confirmation(client, playwright, browser_profiles):
    assert (await client.get("/api/browser/session")).status == 200
    playwright.contexts[-1].state = _state("example.test")
    response = await client.post("/api/browser/session/save", json={"profile_id": "default"})
    assert response.status == 200
    assert browser_profiles.load_state("default") == _state("example.test")


async def test_preview_returns_loaded_profile_and_site_summary(client, playwright, work):
    assert (await client.post("/api/browser/session/load", json={"profile_id": work.id})).status == 200
    playwright.contexts[-1].state = _state("example.test")
    response = await client.get("/api/browser/session/preview")
    assert response.status == 200
    assert await response.json() == {
        "browser_profile_id": work.id,
        "sites": [{"domain": "example.test", "cookies": 1, "local_storage": False, "indexed_db": False}],
    }


async def test_remove_sites_requires_a_non_empty_domain_list(client, work):
    assert (await client.delete(f"/api/browser/profiles/{work.id}/sites", json={"domains": []})).status == 400


async def test_remove_sites_updates_the_saved_profile(client, browser_profiles):
    saved = browser_profiles.create(
        name="Work", icon="bi-briefcase", storage_state=_state("example.test", "auth.example.test", "other.test"),
    )
    response = await client.delete(
        f"/api/browser/profiles/{saved.id}/sites", json={"domains": ["example.test", "auth.example.test"]},
    )
    assert response.status == 200
    assert [site["domain"] for site in (await response.json())["sites"]] == ["other.test"]
    assert browser_profiles.load_state(saved.id) == _state("other.test")


async def test_clear_state_updates_the_saved_profile(client, browser_profiles, work):
    response = await client.delete(f"/api/browser/profiles/{work.id}/state")
    assert response.status == 200
    assert (await response.json())["sites"] == []
    assert browser_profiles.load_state(work.id) == EMPTY_STATE


async def test_delete_rejects_profile_loaded_in_user_browser(client, browser_profiles, work):
    assert (await client.post("/api/browser/session/load", json={"profile_id": work.id})).status == 200
    response = await client.delete(f"/api/browser/profiles/{work.id}")
    assert response.status == 409
    assert await response.json() == {
        "error": "This browser profile is in use",
        "usage": {"loaded_in_browser": True, "agents": []},
    }
    assert browser_profiles.get(work.id) == work


async def test_delete_rejects_assigned_or_live_agent_profiles(client, profiles, settings, browser_profiles, work):
    await _open_agent_browser(client, profiles, settings, browser_profile_id=work.id, agent_id="live-agent",
                              agent_name="Research")
    profiles.save(AgentProfile(id="assigned-agent", name="Recruiting", browser_profile_id=work.id))
    profiles.save(AgentProfile(id="live-agent", name="Research", browser_profile_id="default", enabled=False))
    response = await client.delete(f"/api/browser/profiles/{work.id}")
    assert response.status == 409
    assert (await response.json())["usage"] == {"loaded_in_browser": False, "agents": ["Recruiting", "Research"]}
    assert browser_profiles.get(work.id) == work


async def test_delete_succeeds_after_profile_is_no_longer_in_use(client, browser_profiles, work):
    response = await client.delete(f"/api/browser/profiles/{work.id}")
    assert response.status == 204
    assert work.id not in {profile.id for profile in browser_profiles.list()}
