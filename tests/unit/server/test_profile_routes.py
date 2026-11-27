"""Agent profile HTTP routes.

Focused on the disable-default-agent rule (400 response), the
``?include_disabled=true`` query parameter on the list endpoint, and tool grants.
"""

import pytest

from agents import AgentProfile, get_agent_profile, save_agent_profile
from settings import save_settings

from tests.unit.server.support import FakeSupervisor

pytestmark = pytest.mark.unit


@pytest.fixture
async def client(start_server):
    return await start_server()


async def test_direct_tools_persist_and_browser_grant_is_rejected(start_server):
    supervisor = FakeSupervisor(list={"connections": [{"id": "work", "state": "running"}]})
    client = await start_server(supervisor=supervisor)
    save_agent_profile(AgentProfile(id="test", name="Test", model="m"))
    response = await client.put("/api/profiles/test", json={
        "id": "test", "name": "Test", "tool_categories": ["memory", "integration:work"],
    })
    assert response.status == 200
    assert get_agent_profile("test").tool_categories == ["memory", "integration:work"]
    response = await client.put("/api/profiles/test", json={"id": "test", "name": "Test", "tool_categories": ["browser"]})
    assert response.status == 400
    assert get_agent_profile("test").tool_categories == ["memory", "integration:work"]


async def _profile_ids(client, **params) -> set[str]:
    return {p["id"] for p in await (await client.get("/api/profiles", params=params)).json()}


async def test_list_hides_disabled_profiles_by_default(client):
    save_agent_profile(AgentProfile(id="on", name="On", model="m", enabled=True))
    save_agent_profile(AgentProfile(id="off", name="Off", model="m", enabled=False))
    ids = await _profile_ids(client)
    assert "on" in ids
    assert "off" not in ids


async def test_list_with_include_disabled_returns_all(client):
    save_agent_profile(AgentProfile(id="on", name="On", model="m", enabled=True))
    save_agent_profile(AgentProfile(id="off", name="Off", model="m", enabled=False))
    assert await _profile_ids(client, include_disabled="true") == {"on", "off"}


async def test_disable_non_default_is_allowed(client):
    save_settings({"default_agent": "computron"})
    save_agent_profile(AgentProfile(id="computron", name="C", model="m"))
    save_agent_profile(AgentProfile(id="other", name="Other", model="m"))
    resp = await client.put("/api/profiles/other", json={"id": "other", "name": "Other", "model": "m", "enabled": False})
    assert resp.status == 200
    assert (await resp.json())["enabled"] is False


async def test_disable_default_is_rejected(client):
    save_settings({"default_agent": "computron"})
    save_agent_profile(AgentProfile(id="computron", name="Computron", model="m"))
    resp = await client.put("/api/profiles/computron", json={
        "id": "computron", "name": "Computron", "model": "m", "enabled": False,
    })
    assert resp.status == 400
    body = await resp.json()
    assert body["error"] == "default_agent_cannot_be_disabled"
    assert "default" in body["message"].lower()


async def test_enable_default_is_allowed(client):
    save_settings({"default_agent": "computron"})
    save_agent_profile(AgentProfile(id="computron", name="Computron", model="m"))
    resp = await client.put("/api/profiles/computron", json={
        "id": "computron", "name": "Computron", "model": "m", "enabled": True,
    })
    assert resp.status == 200


async def test_updating_other_fields_on_default_is_allowed(client):
    save_settings({"default_agent": "computron"})
    save_agent_profile(AgentProfile(id="computron", name="C", model="m"))
    resp = await client.put("/api/profiles/computron", json={"id": "computron", "name": "Renamed", "model": "m"})
    assert resp.status == 200
    assert (await resp.json())["name"] == "Renamed"


async def test_disable_default_after_reassignment_is_allowed(client):
    save_settings({"default_agent": "computron"})
    save_agent_profile(AgentProfile(id="computron", name="C", model="m"))
    save_agent_profile(AgentProfile(id="other", name="Other", model="m"))
    save_settings({"default_agent": "other"})
    resp = await client.put("/api/profiles/computron", json={"id": "computron", "name": "C", "model": "m", "enabled": False})
    assert resp.status == 200


async def test_null_browser_profile_disables_browser_capability(client):
    """A null profile selection is the single representation of no access."""
    save_agent_profile(AgentProfile(id="browser-agent", name="Browser Agent", model="m", browser_profile_id="default"))
    response = await client.put("/api/profiles/browser-agent", json={
        "id": "browser-agent", "name": "Browser Agent", "model": "m", "browser_profile_id": None,
    })
    assert response.status == 200
    assert (await response.json())["browser_profile_id"] is None
