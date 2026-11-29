"""Real supervisor polling and skill resolution share immutable run snapshots."""

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

from agent_runtime import AgentFactory
from agents import AgentProfile
from brokering import call_supervisor
from skills import SkillRecord
from tool_catalog import ToolCatalog
from tools import CustomToolRegistry, MemoryStore

from tests.unit.agent_core._execution_inputs import bound_sink

from .fixtures._catalog import make_fake_email_catalog
from .fixtures.fake_email import FakeEmail



async def _no_browser():
    raise AssertionError("These tests never use the browser")

async def test_existing_and_dynamic_skills_keep_snapshot_after_http_grant_edit(integration_app):
    fake = FakeEmail()
    await fake.start()
    try:
        async with integration_app(make_fake_email_catalog(fake)) as h:
            response = await h.client.post("/api/integrations", json={
                "slug": "icloud", "label": "Local", "auth_blob": {
                    "email": fake.user, "password": fake.password,
                }, "operation_grants": ["email.mailboxes.list"],
            })
            assert response.status == 201, await response.text()
            connection_id = (await response.json())["id"]
            h.skills.save(SkillRecord(id="mail", name="Mail", tool_categories=[f"integration:{connection_id}"]))
            snapshot = h.cache.snapshot()
            memory = MemoryStore(Path(h.config.settings.home_dir) / "memory.json")
            catalog = ToolCatalog(
                container_home=Path(h.config.virtual_computer.home_dir), current_browser=_no_browser,
                browser_config=h.config.tools.browser, fetch_dir=Path(h.config.settings.home_dir),
                conversations_dir=Path(h.config.settings.home_dir) / "conversations", conversation_id=lambda: None, publish=lambda _event: None, vision=h.vision, memory=memory,
                routines=h.routine_store, profiles=h.profiles,
                custom_tools=CustomToolRegistry(Path(h.config.settings.home_dir) / "registry.json", Path(h.config.virtual_computer.home_dir)), custom_tools_enabled=lambda: False,
                desktop=None, invoke=h.integrations.invoke,
            )
            factory = AgentFactory(
                profiles=h.profiles, skills=h.skills, get_provider=h.providers.get,
                tool_categories=catalog.categories, base_tools=catalog.base_tools, memory=memory,
            )
            profile = AgentProfile(id="test", name="Test", model="test", skills=["mail"])

            async def spawn_agent():
                raise AssertionError("No children should run in this test")

            initial = await factory.build_capabilities(
                profile, spawn_agent=spawn_agent, connections=snapshot,
            )
            dynamic = await factory.build_capabilities(
                profile.model_copy(update={"skills": []}),
                spawn_agent=spawn_agent, connections=snapshot,
            )
            assert any(t.__name__.startswith("list_email_folders_") for t in initial.tools)
            response = await h.client.patch(
                f"/api/integrations/{connection_id}", json={"operation_grants": []},
            )
            assert response.status == 200, await response.text()
            assert h.cache.snapshot()[0].operation_grants == frozenset()
            with bound_sink(MagicMock(), capabilities=dynamic):
                load_skill = next(t for t in dynamic.tools if t.__name__ == "load_skill")
                assert "Loaded skill" in await load_skill("Mail")
            assert any(t.__name__.startswith("list_email_folders_") for t in dynamic.tools)
            assert any(t.__name__.startswith("list_email_folders_") for t in initial.tools)

            next_run = await factory.build_capabilities(
                profile, spawn_agent=spawn_agent, connections=h.cache.snapshot(),
            )
            assert not any(t.__name__.startswith("list_email_folders_") for t in next_run.tools)

            response = await h.client.delete(f"/api/integrations/{connection_id}")
            assert response.status == 204
            assert h.cache.snapshot() == ()
    finally:
        await fake.stop()


async def test_background_poll_observes_supervisor_changes_without_http_or_agent_reads(integration_app):
    fake = FakeEmail()
    await fake.start()
    try:
        async with integration_app(make_fake_email_catalog(fake)) as h:
            response = await h.client.post("/api/integrations", json={
                "slug": "icloud", "label": "Local", "auth_blob": {
                    "email": fake.user, "password": fake.password,
                }, "operation_grants": ["email.mailboxes.list"],
            })
            assert response.status == 201, await response.text()
            connection_id = (await response.json())["id"]
            before = h.cache.snapshot()
            # Bypass the app routes: only periodic discovery can observe this.
            await call_supervisor(
                "remove", {"id": connection_id}, app_sock_path=h.supervisor.app_sock_path,
            )
            async with asyncio.timeout(2):
                while h.cache.snapshot():
                    await asyncio.sleep(.01)
            assert before[0].id == connection_id
            assert h.cache.available
    finally:
        await fake.stop()
