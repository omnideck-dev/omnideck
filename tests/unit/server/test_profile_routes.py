"""Agent profile HTTP routes.

Focused on the disable-default-agent rule (400 response), the
``?include_disabled=true`` query parameter on the list endpoint, and tool grants.
"""

import pytest

from agents import AgentProfile
from conversations import ConversationFiles
from routines import RoutineStore

from tests.unit.server.support import FakeSupervisor

pytestmark = pytest.mark.unit


@pytest.fixture
async def client(start_server):
    return await start_server()


async def test_direct_tools_persist_and_browser_grant_is_rejected(start_server, profiles):
    supervisor = FakeSupervisor(list={"connections": [{"id": "work", "state": "running"}]})
    client = await start_server(supervisor=supervisor)
    profiles.save(AgentProfile(id="test", name="Test", model="m"))
    response = await client.put("/api/profiles/test", json={
        "id": "test", "name": "Test", "tool_categories": ["memory", "integration:work"],
    })
    assert response.status == 200
    assert profiles.get("test").tool_categories == ["memory", "integration:work"]
    response = await client.put("/api/profiles/test", json={"id": "test", "name": "Test", "tool_categories": ["browser"]})
    assert response.status == 400
    assert profiles.get("test").tool_categories == ["memory", "integration:work"]


async def _profile_ids(client, **params) -> set[str]:
    return {p["id"] for p in await (await client.get("/api/profiles", params=params)).json()}


async def test_list_hides_disabled_profiles_by_default(client, profiles):
    profiles.save(AgentProfile(id="on", name="On", model="m", enabled=True))
    profiles.save(AgentProfile(id="off", name="Off", model="m", enabled=False))
    ids = await _profile_ids(client)
    assert "on" in ids
    assert "off" not in ids


async def test_list_with_include_disabled_returns_all(client, profiles):
    profiles.save(AgentProfile(id="on", name="On", model="m", enabled=True))
    profiles.save(AgentProfile(id="off", name="Off", model="m", enabled=False))
    assert await _profile_ids(client, include_disabled="true") == {"on", "off"}


async def test_disable_non_default_is_allowed(client, profiles, settings):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="C", model="m"))
    profiles.save(AgentProfile(id="other", name="Other", model="m"))
    resp = await client.put("/api/profiles/other", json={"id": "other", "name": "Other", "model": "m", "enabled": False})
    assert resp.status == 200
    assert (await resp.json())["enabled"] is False


async def test_disable_default_is_rejected(client, profiles, settings):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="Computron", model="m"))
    resp = await client.put("/api/profiles/computron", json={
        "id": "computron", "name": "Computron", "model": "m", "enabled": False,
    })
    assert resp.status == 400
    body = await resp.json()
    assert body["error"] == "default_agent_cannot_be_disabled"
    assert "default" in body["message"].lower()


async def test_enable_default_is_allowed(client, profiles, settings):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="Computron", model="m"))
    resp = await client.put("/api/profiles/computron", json={
        "id": "computron", "name": "Computron", "model": "m", "enabled": True,
    })
    assert resp.status == 200


async def test_updating_other_fields_on_default_is_allowed(client, profiles, settings):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="C", model="m"))
    resp = await client.put("/api/profiles/computron", json={"id": "computron", "name": "Renamed", "model": "m"})
    assert resp.status == 200
    assert (await resp.json())["name"] == "Renamed"


async def test_disable_default_after_reassignment_is_allowed(client, profiles, settings):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="C", model="m"))
    profiles.save(AgentProfile(id="other", name="Other", model="m"))
    settings.save({"default_agent": "other"})
    resp = await client.put("/api/profiles/computron", json={"id": "computron", "name": "C", "model": "m", "enabled": False})
    assert resp.status == 200


async def test_null_browser_profile_disables_browser_capability(client, profiles):
    """A null profile selection is the single representation of no access."""
    profiles.save(AgentProfile(id="browser-agent", name="Browser Agent", model="m", browser_profile_id="default"))
    response = await client.put("/api/profiles/browser-agent", json={
        "id": "browser-agent", "name": "Browser Agent", "model": "m", "browser_profile_id": None,
    })
    assert response.status == 200
    assert (await response.json())["browser_profile_id"] is None


async def test_usage_reads_the_app_routine_store(
    start_server, profiles, routine_store: RoutineStore, tmp_path,
):
    profiles.save(AgentProfile(id="writer", name="Writer", model="m"))
    routine = routine_store.create_routine("Weekly report")
    task = routine_store.create_tasks(routine.id, [{"description": "Draft", "instruction": "Write the report", "agent_profile": "writer"}])[0]
    other = RoutineStore(tmp_path / "other_routines", default_timezone="UTC", delete_history=ConversationFiles(tmp_path / "other").delete_conversation)
    other.create_tasks(other.create_routine("Other").id, [{"description": "Elsewhere", "instruction": "Do it", "agent_profile": "writer"}])
    client = await start_server()
    response = await client.get("/api/profiles/writer/usage")
    assert response.status == 200
    assert (await response.json())["usage"] == [{
        "routine_id": routine.id, "routine_description": "Weekly report",
        "task_id": task.id, "task_description": "Draft",
    }]


def _routine_using(routine_store: RoutineStore, profile_id: str) -> None:
    routine = routine_store.create_routine("Digest")
    routine_store.create_tasks(routine.id, [{"description": "Draft", "instruction": "Write", "agent_profile": profile_id}])


async def test_delete_default_is_rejected(client, profiles, settings):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="Computron", model="m"))
    resp = await client.delete("/api/profiles/computron")
    assert resp.status == 409
    body = await resp.json()
    assert body["error"] == "default_agent_cannot_be_deleted"
    assert "default" in body["message"].lower()
    assert profiles.get("computron") is not None


async def test_default_that_is_also_used_by_a_routine_reports_the_default_first(
    client, profiles, settings, routine_store,
):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="Computron", model="m"))
    _routine_using(routine_store, "computron")
    resp = await client.delete("/api/profiles/computron")
    assert resp.status == 409
    body = await resp.json()
    assert body["error"] == "default_agent_cannot_be_deleted"
    assert "usage" not in body


async def test_non_default_used_by_a_routine_still_reports_the_usage(client, profiles, settings, routine_store):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="other", name="Other", model="m"))
    _routine_using(routine_store, "other")
    resp = await client.delete("/api/profiles/other")
    assert resp.status == 409
    body = await resp.json()
    assert body["error"] == "Profile is in use by tasks"
    assert [item["routine_description"] for item in body["usage"]] == ["Digest"]
    assert profiles.get("other") is not None


async def test_missing_default_setting_protects_the_built_in_agent(client, profiles, settings):
    settings.save({"setup_complete": True})
    profiles.save(AgentProfile(id="omnideck", name="Omnideck", model="m"))
    agents = await (await client.get("/api/agents")).json()
    resp = await client.delete("/api/profiles/omnideck")
    assert agents["default"] == "omnideck"
    assert resp.status == 409
    assert (await resp.json())["error"] == "default_agent_cannot_be_deleted"
    assert profiles.get("omnideck") is not None


async def test_missing_default_setting_does_not_protect_other_agents(client, profiles, settings):
    settings.save({"setup_complete": True})
    profiles.save(AgentProfile(id="other", name="Other", model="m"))
    resp = await client.delete("/api/profiles/other")
    assert resp.status == 204


async def test_delete_non_default_is_allowed(client, profiles, settings):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="C", model="m"))
    profiles.save(AgentProfile(id="other", name="Other", model="m"))
    resp = await client.delete("/api/profiles/other")
    assert resp.status == 204
    assert profiles.get("other") is None
    assert profiles.get("computron") is not None


async def test_delete_old_default_after_reassignment_is_allowed(client, profiles, settings):
    settings.save({"default_agent": "computron"})
    profiles.save(AgentProfile(id="computron", name="C", model="m"))
    profiles.save(AgentProfile(id="other", name="Other", model="m"))
    settings.save({"default_agent": "other"})
    resp = await client.delete("/api/profiles/computron")
    assert resp.status == 204
    assert profiles.get("computron") is None


async def test_delete_missing_profile_is_not_found(client):
    resp = await client.delete("/api/profiles/ghost")
    assert resp.status == 404
