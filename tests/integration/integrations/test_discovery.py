"""Real supervisor polling and skill resolution share immutable run snapshots."""

import asyncio
from pathlib import Path

import pytest

from agent_runtime import AgentFactory
from agents import AgentProfile
from integrations import call_supervisor
from tests.fake_api import FakeApi
from routines import make_routine_tools
from skills import SkillRecord
from tool_catalog import ToolCatalog
from tools import CustomToolRegistry, MemoryStore

from tests.fast_discovery_polls import fast_discovery_polls
from tests.provider_clients import provider_client

from .fixtures._catalog import make_fake_email_catalog
from .fixtures.fake_email import FakeEmail

pytestmark = pytest.mark.usefixtures("trust_fake_email")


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
            snapshot = await h.discover()
            assert (await h.categories())[f"integration:{connection_id}"]["tools"]
            memory = MemoryStore(Path(h.config.settings.home_dir) / "memory.json")
            catalog = ToolCatalog(
                container_home=Path(h.config.virtual_computer.home_dir), current_browser=_no_browser,
                browser_config=h.config.tools.browser, fetch_dir=Path(h.config.settings.home_dir),
                conversations_dir=Path(h.config.settings.home_dir) / "conversations", conversation_id=lambda: None, publish=lambda _event: None, vision=h.vision, memory=memory,
                planning_tools=make_routine_tools(h.routine_store, h.profiles),
                custom_tools=CustomToolRegistry(Path(h.config.settings.home_dir) / "registry.json", Path(h.config.virtual_computer.home_dir)), custom_tools_enabled=lambda: False,
                desktop=None, invoke=h.integrations.invoke,
            )
            factory = AgentFactory(
                profiles=h.profiles, skills=h.skills, get_client=lambda _name: provider_client(FakeApi()),
                tool_categories=catalog.categories, base_tools=catalog.base_tools, memory=memory,
            )
            profile = AgentProfile(id="test", name="Test", provider="fake", model="test", skills=["mail"])

            async def spawn_agent():
                raise AssertionError("No children should run in this test")

            initial = await factory.prepare(
                profile, spawn_agent=spawn_agent, connections=snapshot,
            )
            dynamic = await factory.prepare(
                profile.model_copy(update={"skills": []}),
                spawn_agent=spawn_agent, connections=snapshot,
            )
            assert any(t.__name__.startswith("list_email_folders_") for t in initial.capabilities.tools)
            response = await h.client.patch(
                f"/api/integrations/{connection_id}", json={"operation_grants": []},
            )
            assert response.status == 200, await response.text()
            assert (await h.categories())[f"integration:{connection_id}"]["tools"] == []
            fresh = await h.discover()
            assert fresh[0].operation_grants == frozenset()
            load_skill = next(t for t in dynamic.capabilities.tools if t.__name__ == "load_skill")
            assert "Loaded skill" in await load_skill("Mail")
            assert any(t.__name__.startswith("list_email_folders_") for t in dynamic.capabilities.tools)
            assert any(t.__name__.startswith("list_email_folders_") for t in initial.capabilities.tools)

            next_run = await factory.prepare(
                profile, spawn_agent=spawn_agent, connections=fresh,
            )
            assert not any(t.__name__.startswith("list_email_folders_") for t in next_run.capabilities.tools)

            response = await h.client.delete(f"/api/integrations/{connection_id}")
            assert response.status == 204
            assert not any(category.startswith("integration:") for category in await h.categories())
            assert await h.discover() == ()
    finally:
        await fake.stop()


async def test_background_poll_observes_supervisor_changes_without_http_or_agent_reads(integration_app):
    fake = FakeEmail()
    await fake.start()
    try:
        with fast_discovery_polls():
            async with integration_app(make_fake_email_catalog(fake)) as h:
                body = {
                    "slug": "icloud", "label": "Local", "auth_blob": {
                        "email": fake.user, "password": fake.password,
                    }, "operation_grants": ["email.mailboxes.list"],
                }
                response = await h.client.post("/api/integrations", json=body)
                assert response.status == 201, await response.text()
                removed = f"integration:{(await response.json())['id']}"
                assert removed in await h.categories()

                async def supervisor(verb, args):
                    return await call_supervisor(verb, args, app_sock_path=h.supervisor.app_sock_path)

                await supervisor("remove", {"id": removed.removeprefix("integration:")})
                async with asyncio.timeout(2):
                    while removed in await h.categories():
                        await asyncio.sleep(.01)
                added = await supervisor("add", {**body, "kind": "integration", "user_suffix": "again"})
                async with asyncio.timeout(2):
                    while f"integration:{added['id']}" not in await h.categories():
                        await asyncio.sleep(.01)
    finally:
        await fake.stop()
