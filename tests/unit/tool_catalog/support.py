from routines import make_routine_tools
from tool_catalog import ToolCatalog
from settings import BrowserToolsConfig, DesktopConfig
from tools import CustomToolRegistry, Desktop, MemoryStore

from tests.unit.server.support import FakeIntegrationService


async def _no_browser():
    raise AssertionError("The catalog tests never use the browser")


def make_catalog(tmp_path, routine_store, profiles, vision, *, custom_tools_enabled=lambda: True, desktop_enabled=True):
    desktop = Desktop(DesktopConfig(), publish=lambda _event: None, vision=vision) if desktop_enabled else None
    return ToolCatalog(
        container_home=tmp_path / "vc", current_browser=_no_browser, browser_config=BrowserToolsConfig(), fetch_dir=tmp_path, conversations_dir=tmp_path / "conversations",
        conversation_id=lambda: None, publish=lambda _event: None, vision=vision,
        memory=MemoryStore(tmp_path / "memory.json"),
        custom_tools=CustomToolRegistry(tmp_path / "registry.json", tmp_path / "vc" / "scripts"), planning_tools=make_routine_tools(routine_store, profiles),
        custom_tools_enabled=custom_tools_enabled, desktop=desktop,
        invoke=FakeIntegrationService().invoke,
    )
