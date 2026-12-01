"""Tests for server._profile_routes HTTP handlers.

Focused on the disable-default-agent rule (400 response) and the
``?include_disabled=true`` query parameter on the list endpoint.
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from agents._agent_profiles import AgentProfile, save_agent_profile, get_agent_profile
from server._profile_routes import (
    handle_delete_profile,
    handle_list_agents,
    handle_list_profiles,
    handle_update_profile,
)
from tasks._file_store import FileTaskStore


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    """Point profiles, settings and routines at temp paths."""
    monkeypatch.setattr(
        "agents._agent_profiles._profiles_dir",
        lambda: tmp_path / "agent_profiles",
    )
    monkeypatch.setattr(
        "settings._settings_path",
        lambda: tmp_path / "settings.json",
    )
    # Deleting a profile checks which routines use it.
    monkeypatch.setattr("tasks._singleton._store", FileTaskStore(tmp_path / "routines"))


def _make_request(*, match_info=None, json_body=None, query=None):
    """Build a minimal aiohttp.web.Request-ish double."""
    req = MagicMock()
    req.match_info = match_info or {}
    req.query = query or {}
    if json_body is not None:
        req.json = AsyncMock(return_value=json_body)
    return req


@pytest.mark.unit
async def test_direct_tools_persist_and_browser_grant_is_rejected(monkeypatch):
    monkeypatch.setattr("server._integration_selections.supervisor_call", AsyncMock(return_value={
        "connections": [{"id": "work", "state": "running"}],
    }))
    save_agent_profile(AgentProfile(id="test", name="Test", model="m"))
    request = _make_request(
        match_info={"id": "test"},
        json_body={"id": "test", "name": "Test", "tool_categories": ["memory", "integration:work"]},
    )
    from server._integration_selections import SELECTION_MUTATION_LOCK
    request.app[SELECTION_MUTATION_LOCK] = asyncio.Lock()
    response = await handle_update_profile(request)
    assert response.status == 200
    assert get_agent_profile("test").tool_categories == ["memory", "integration:work"]
    response = await handle_update_profile(_make_request(
        match_info={"id": "test"},
        json_body={"id": "test", "name": "Test", "tool_categories": ["browser"]},
    ))
    assert response.status == 400
    assert get_agent_profile("test").tool_categories == ["memory", "integration:work"]


@pytest.mark.unit
class TestListProfilesFilter:
    """Query-param filtering on GET /api/profiles."""

    async def test_default_hides_disabled(self):
        """Without ?include_disabled, only enabled profiles are returned."""
        save_agent_profile(AgentProfile(id="on", name="On", model="m", enabled=True))
        save_agent_profile(AgentProfile(id="off", name="Off", model="m", enabled=False))

        req = _make_request(query={})
        resp = await handle_list_profiles(req)
        body = json.loads(resp.body)
        ids = {p["id"] for p in body}
        assert "on" in ids
        assert "off" not in ids

    async def test_include_disabled_returns_all(self):
        """?include_disabled=true returns every profile."""
        save_agent_profile(AgentProfile(id="on", name="On", model="m", enabled=True))
        save_agent_profile(AgentProfile(id="off", name="Off", model="m", enabled=False))

        req = _make_request(query={"include_disabled": "true"})
        resp = await handle_list_profiles(req)
        body = json.loads(resp.body)
        ids = {p["id"] for p in body}
        assert ids == {"on", "off"}


@pytest.mark.unit
class TestDisableDefaultRule:
    """PUT /api/profiles/{id} refuses to disable whatever is the default."""

    async def test_disable_non_default_is_allowed(self):
        """Disabling a profile that isn't the default succeeds."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="C", model="m"))
        save_agent_profile(AgentProfile(id="other", name="Other", model="m"))

        req = _make_request(
            match_info={"id": "other"},
            json_body={"id": "other", "name": "Other", "model": "m", "enabled": False},
        )
        resp = await handle_update_profile(req)
        assert resp.status == 200
        body = json.loads(resp.body)
        assert body["enabled"] is False

    async def test_disable_default_is_rejected(self):
        """Disabling the currently-set default_agent returns 400."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="Computron", model="m"))

        req = _make_request(
            match_info={"id": "computron"},
            json_body={"id": "computron", "name": "Computron", "model": "m", "enabled": False},
        )
        resp = await handle_update_profile(req)
        assert resp.status == 400
        body = json.loads(resp.body)
        assert body["error"] == "default_agent_cannot_be_disabled"
        assert "default" in body["message"].lower()

    async def test_enable_default_is_allowed(self):
        """Setting enabled=True on the default is fine (no-op)."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="Computron", model="m"))

        req = _make_request(
            match_info={"id": "computron"},
            json_body={"id": "computron", "name": "Computron", "model": "m", "enabled": True},
        )
        resp = await handle_update_profile(req)
        assert resp.status == 200

    async def test_updating_other_fields_on_default_is_allowed(self):
        """Changing name/description on the default doesn't trigger the rule."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="C", model="m"))

        req = _make_request(
            match_info={"id": "computron"},
            json_body={"id": "computron", "name": "Renamed", "model": "m"},
        )
        resp = await handle_update_profile(req)
        assert resp.status == 200
        body = json.loads(resp.body)
        assert body["name"] == "Renamed"

    async def test_disable_default_after_reassignment_is_allowed(self):
        """Once default moves off a profile, that profile can be disabled."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="C", model="m"))
        save_agent_profile(AgentProfile(id="other", name="Other", model="m"))

        # Move default to "other", then disable computron
        save_settings({"default_agent": "other"})
        req = _make_request(
            match_info={"id": "computron"},
            json_body={"id": "computron", "name": "C", "model": "m", "enabled": False},
        )
        resp = await handle_update_profile(req)
        assert resp.status == 200


@pytest.mark.unit
class TestDeleteDefaultRule:
    """DELETE /api/profiles/{id} refuses to delete whatever is the default."""

    async def test_delete_default_is_rejected(self):
        """Deleting the current default returns 409 and keeps the profile."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="Computron", model="m"))

        resp = await handle_delete_profile(_make_request(match_info={"id": "computron"}))

        assert resp.status == 409
        body = json.loads(resp.body)
        assert body["error"] == "default_agent_cannot_be_deleted"
        assert "default" in body["message"].lower()
        assert get_agent_profile("computron") is not None

    async def test_default_that_is_also_used_by_a_routine_reports_the_default_first(self, monkeypatch):
        """The default-agent reason wins over the routine-usage reason."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="Computron", model="m"))
        monkeypatch.setattr(
            "server._profile_routes._get_profile_usage",
            lambda profile_id: [{"routine_id": "r1", "routine_description": "Digest"}],
        )

        resp = await handle_delete_profile(_make_request(match_info={"id": "computron"}))

        assert resp.status == 409
        body = json.loads(resp.body)
        assert body["error"] == "default_agent_cannot_be_deleted"
        assert "usage" not in body

    async def test_non_default_used_by_a_routine_still_reports_the_usage(self, monkeypatch):
        """A profile that is not the default keeps the routine-usage conflict."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="C", model="m"))
        save_agent_profile(AgentProfile(id="other", name="Other", model="m"))
        usage = [{"routine_id": "r1", "routine_description": "Digest"}]
        monkeypatch.setattr("server._profile_routes._get_profile_usage", lambda profile_id: usage)

        resp = await handle_delete_profile(_make_request(match_info={"id": "other"}))

        assert resp.status == 409
        body = json.loads(resp.body)
        assert body["error"] == "Profile is in use by tasks"
        assert body["usage"] == usage
        assert get_agent_profile("other") is not None

    async def test_missing_default_setting_protects_the_built_in_agent(self, tmp_path):
        """A settings file without default_agent counts as the built-in default."""
        (tmp_path / "settings.json").write_text(json.dumps({"setup_complete": True}))
        save_agent_profile(AgentProfile(id="omnideck", name="Omnideck", model="m"))

        agents = json.loads((await handle_list_agents(_make_request())).body)
        resp = await handle_delete_profile(_make_request(match_info={"id": "omnideck"}))

        assert agents["default"] == "omnideck"
        assert resp.status == 409
        assert json.loads(resp.body)["error"] == "default_agent_cannot_be_deleted"
        assert get_agent_profile("omnideck") is not None

    async def test_missing_default_setting_does_not_protect_other_agents(self, tmp_path):
        (tmp_path / "settings.json").write_text(json.dumps({"setup_complete": True}))
        save_agent_profile(AgentProfile(id="other", name="Other", model="m"))

        resp = await handle_delete_profile(_make_request(match_info={"id": "other"}))

        assert resp.status == 204

    async def test_delete_built_in_default_is_rejected(self):
        """The shipped default ID is protected while it is the default."""
        from settings import save_settings

        save_settings({"default_agent": "omnideck"})
        save_agent_profile(AgentProfile(id="omnideck", name="Omnideck", model="m"))

        resp = await handle_delete_profile(_make_request(match_info={"id": "omnideck"}))

        assert resp.status == 409
        assert get_agent_profile("omnideck") is not None

    async def test_delete_non_default_is_allowed(self):
        """Deleting a profile that isn't the default still succeeds."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="C", model="m"))
        save_agent_profile(AgentProfile(id="other", name="Other", model="m"))

        resp = await handle_delete_profile(_make_request(match_info={"id": "other"}))

        assert resp.status == 204
        assert get_agent_profile("other") is None
        assert get_agent_profile("computron") is not None

    async def test_delete_old_default_after_reassignment_is_allowed(self):
        """Once the default moves off a profile, that profile can be deleted."""
        from settings import save_settings

        save_settings({"default_agent": "computron"})
        save_agent_profile(AgentProfile(id="computron", name="C", model="m"))
        save_agent_profile(AgentProfile(id="other", name="Other", model="m"))

        save_settings({"default_agent": "other"})
        resp = await handle_delete_profile(_make_request(match_info={"id": "computron"}))

        assert resp.status == 204
        assert get_agent_profile("computron") is None

    async def test_delete_missing_profile_is_not_found(self):
        resp = await handle_delete_profile(_make_request(match_info={"id": "ghost"}))

        assert resp.status == 404


@pytest.mark.unit
async def test_null_browser_profile_disables_browser_capability():
    """A null profile selection is the single representation of no access."""
    save_agent_profile(
        AgentProfile(
            id="browser-agent",
            name="Browser Agent",
            model="m",
            browser_profile_id="default",
        )
    )
    req = _make_request(
        match_info={"id": "browser-agent"},
        json_body={
            "id": "browser-agent",
            "name": "Browser Agent",
            "model": "m",
            "browser_profile_id": None,
        },
    )

    response = await handle_update_profile(req)

    assert response.status == 200
    assert json.loads(response.body)["browser_profile_id"] is None
