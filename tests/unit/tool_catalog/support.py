from tool_catalog import ToolCatalog
from tools import CustomToolRegistry, MemoryStore

from tests.unit.server.support import FakeIntegrationService


def make_catalog(tmp_path, routine_store, profiles, vision, *, custom_tools_enabled=lambda: True, desktop_enabled=True):
    return ToolCatalog(
        container_home=tmp_path / "vc", fetch_dir=tmp_path, conversations_dir=tmp_path / "conversations",
        conversation_id=lambda: None, publish=lambda _event: None, vision=vision,
        memory=MemoryStore(tmp_path / "memory.json"),
        custom_tools=CustomToolRegistry(tmp_path / "registry.json", tmp_path / "vc" / "scripts"), routines=routine_store,
        profiles=profiles, custom_tools_enabled=custom_tools_enabled, desktop_enabled=desktop_enabled,
        invoke=FakeIntegrationService().invoke,
    )
