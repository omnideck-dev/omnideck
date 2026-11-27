"""Deletion and stale-editor saves use real stores with a controlled supervisor."""

import asyncio
import os
from pathlib import Path

import pytest

from agents import AgentProfile, get_agent_profile, save_agent_profile
from brokering import SupervisorError
from settings import load_config
from integrations import IntegrationConnectionCache
from skills import SkillRecord, get_skill_record, save_skill_record

from tests.unit.server.support import FakeIntegrationService, FakeSupervisor

pytestmark = pytest.mark.unit

CATEGORIES = ["memory", "integration:deleted", "integration:kept"]


class CountingService(FakeIntegrationService):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def list_connections(self) -> list[dict]:
        self.calls += 1
        return []


@pytest.fixture(autouse=True)
def records():
    for enabled in (True, False):
        save_agent_profile(AgentProfile(id=str(enabled), name=f"Agent {enabled}", enabled=enabled,
                                        skills=["skill"], system_prompt="Keep instructions", tool_categories=CATEGORIES))
    save_skill_record(SkillRecord(id="skill", name="Skill", prompt="Keep skill instructions", tool_categories=CATEGORIES))


@pytest.fixture
def server(start_server):
    async def start(supervisor):
        service = CountingService()
        cache = IntegrationConnectionCache(service, poll_interval=60)
        client = await start_server(supervisor=supervisor, integration_cache=cache)
        await cache.wait_loaded()
        return client, service
    return start


@pytest.mark.parametrize("absent", [False, True])
async def test_delete_cleans_profiles_including_disabled_and_skills(server, absent):
    client, service = await server(FakeSupervisor(remove=SupervisorError("NOT_FOUND", "Absent") if absent else {}))
    before = [get_agent_profile(str(enabled)).model_dump() for enabled in (True, False)]
    skill_before = get_skill_record("skill").model_dump()
    assert (await client.delete("/api/integrations/deleted")).status == 204
    for original in before:
        original["tool_categories"] = ["memory", "integration:kept"]
        assert get_agent_profile(original["id"]).model_dump() == original
    skill_before["tool_categories"] = ["memory", "integration:kept"]
    assert get_skill_record("skill").model_dump() == skill_before
    assert service.calls == 2


@pytest.mark.parametrize("error", [OSError("Offline"), SupervisorError("PERMISSION_DENIED", "Denied")])
async def test_failed_delete_preserves_all_assignments(server, error):
    client, service = await server(FakeSupervisor(remove=error))
    assert (await client.delete("/api/integrations/deleted")).status in (403, 503)
    for record in (get_agent_profile("True"), get_agent_profile("False"), get_skill_record("skill")):
        assert "integration:deleted" in record.tool_categories
    assert service.calls == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a read-only file")
async def test_partial_cleanup_can_be_retried_after_connection_is_gone(server):
    answers = iter([{}, SupervisorError("NOT_FOUND", "Absent")])

    def remove(_args):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    client, _service = await server(FakeSupervisor(remove=remove))
    skill_file = Path(load_config().settings.home_dir) / "skills" / "skill.json"
    skill_file.chmod(0o444)
    try:
        assert (await client.delete("/api/integrations/deleted")).status == 503
    finally:
        skill_file.chmod(0o644)
    assert "integration:deleted" not in get_agent_profile("True").tool_categories
    assert "integration:deleted" in get_skill_record("skill").tool_categories
    assert (await client.delete("/api/integrations/deleted")).status == 204
    assert "integration:deleted" not in get_skill_record("skill").tool_categories


def _stale_save(client, kind: str):
    if kind == "agent":
        return client.put("/api/profiles/True", json=get_agent_profile("True").model_dump())
    return client.put("/api/skills/skill", json=get_skill_record("skill").model_dump())


def _saved(kind: str):
    return get_agent_profile("True") if kind == "agent" else get_skill_record("skill")


@pytest.mark.parametrize("kind", ["agent", "skill"])
async def test_stale_save_strips_deleted_connection_but_keeps_stopped_connection(server, kind):
    client, _service = await server(FakeSupervisor(list={"connections": [{"id": "kept", "state": "stopped"}]}))
    assert (await _stale_save(client, kind)).status == 200
    assert _saved(kind).tool_categories == ["memory", "integration:kept"]


@pytest.mark.parametrize("result", [OSError("Offline"), {}, {"connections": None}, {"connections": [{}]}])
async def test_unavailable_or_invalid_authoritative_list_never_erases_selections(server, result):
    client, _service = await server(FakeSupervisor(list=result))
    assert (await _stale_save(client, "skill")).status == 503
    assert get_skill_record("skill").tool_categories == CATEGORIES


async def test_save_waits_for_delete_cleanup_then_cannot_restore_connection(server):
    deleting, finish_delete = asyncio.Event(), asyncio.Event()

    async def remove(_args):
        deleting.set()
        await finish_delete.wait()
        return {}

    supervisor = FakeSupervisor(remove=remove, list={"connections": [{"id": "kept"}]})
    client, _service = await server(supervisor)
    stale = get_agent_profile("True").model_dump()
    deletion = asyncio.create_task(client.delete("/api/integrations/deleted"))
    await deleting.wait()
    saving = asyncio.create_task(client.put("/api/profiles/True", json=stale))
    await asyncio.sleep(0.05)
    assert [verb for verb, _args in supervisor.calls] == ["remove"]
    finish_delete.set()
    response, saved = await asyncio.gather(deletion, saving)
    assert response.status == 204
    assert saved.status == 200
    assert get_agent_profile("True").tool_categories == ["memory", "integration:kept"]
