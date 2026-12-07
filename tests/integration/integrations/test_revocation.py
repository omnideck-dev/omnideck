"""HTTP grant edits update discovery and invalidate previously issued tools."""

from pathlib import Path

import pytest

from integrations import IntegrationPermissionDenied
from routines import make_routine_tools
from tool_catalog import ToolCatalog
from tools import CustomToolRegistry, MemoryStore

from .fixtures._catalog import make_fake_email_catalog
from .fixtures.fake_email import FakeEmail

pytestmark = pytest.mark.usefixtures("trust_fake_email")


async def _no_browser():
    raise AssertionError("These tests never use the browser")

async def test_revocation_removes_discovery_and_blocks_previously_usable_operation(integration_app):
    fake = FakeEmail()
    await fake.start()
    try:
        async with integration_app(make_fake_email_catalog(fake)) as h:
            response = await h.client.post(
                "/api/integrations",
                json={
                    "slug": "icloud",
                    "label": "Local email",
                    "auth_blob": {"email": fake.user, "password": fake.password},
                    "operation_grants": ["email.mailboxes.list"],
                },
            )
            assert response.status == 201, await response.text()
            record = await response.json()
            iid = record["id"]
            run_snapshot = await h.discover()
            category_id = f"integration:{iid}"
            categories_for = ToolCatalog(
                container_home=Path(h.config.virtual_computer.home_dir), current_browser=_no_browser,
                browser_config=h.config.tools.browser, fetch_dir=Path(h.config.settings.home_dir),
                conversations_dir=Path(h.config.settings.home_dir) / "conversations", conversation_id=lambda: None, publish=lambda _event: None, vision=h.vision,
                memory=MemoryStore(Path(h.config.settings.home_dir) / "memory.json"), planning_tools=make_routine_tools(h.routine_store, h.profiles),
                custom_tools=CustomToolRegistry(Path(h.config.settings.home_dir) / "registry.json", Path(h.config.virtual_computer.home_dir)), custom_tools_enabled=lambda: False,
                desktop=None, invoke=h.integrations.invoke,
            ).categories
            categories = await categories_for(run_snapshot)
            old_tools = categories[category_id].tools
            assert len(old_tools) == 1
            assert old_tools[0].__name__.startswith("list_email_folders_")
            assert "integration_id" not in old_tools[0].definition()["function"]["parameters"]["properties"]
            assert "INBOX" in await old_tools[0]()
            with pytest.raises(ValueError, match="routing cannot be overridden"):
                await old_tools[0](integration_id="another-account")

            saved = await h.client.patch(f"/api/integrations/{iid}", json={"operation_grants": []})
            assert saved.status == 200, await saved.text()
            assert (await h.categories())[category_id]["tools"] == []
            categories = await categories_for(await h.discover())
            assert categories[category_id].tools == []
            assert (await categories_for(run_snapshot))[category_id].tools
            with pytest.raises(IntegrationPermissionDenied):
                await h.integrations.invoke(iid, "email.mailboxes.list", {})
            # A tool retained by an in-flight agent is still gated by the broker.
            assert "not granted" in await old_tools[0]()
    finally:
        await fake.stop()
