"""Resolve Browser, Tab, and Document state at the agent-tool boundary."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from playwright.async_api import Error as PlaywrightError

from browser import Browser
from browser import Document
from browser import BrowserToolError
from browser import Tab
from providers import VisionModel
from settings import BrowserToolsConfig
from tools._events import Publish


class BrowserToolContext:
    """What every browser tool needs: the current browser and the app services."""

    _current_browser: Callable[[], Awaitable[Browser]]
    _publish: Publish
    _vision: VisionModel
    _home_dir: Path
    _config: BrowserToolsConfig

    async def current_browser(self) -> Browser:
        """Return the browser bound to the current agent execution."""
        return await self._current_browser()

    async def get_document(
        self,
        tool_name: str,
        *,
        tab: str,
    ) -> tuple[Browser, Tab, Document]:
        """Resolve one tool call's browser, tab, and selected document."""
        try:
            browser, resolved_tab = await self.get_tab(tool_name, tab=tab)
            document = await resolved_tab.document()
        except ValueError as exc:
            raise BrowserToolError(str(exc), tool=tool_name) from exc
        except (PlaywrightError, RuntimeError) as exc:
            raise BrowserToolError(
                "Unable to access browser page",
                tool=tool_name,
            ) from exc
        if resolved_tab.url in {"", "about:blank"}:
            raise BrowserToolError("Navigate to a page first.", tool=tool_name)
        return browser, resolved_tab, document

    async def get_tab(self, tool_name: str, *, tab: str) -> tuple[Browser, Tab]:
        """Resolve an agent tab ID against the current browser."""
        try:
            browser = await self.current_browser()
            resolved_tab = browser.get_tab(tab)
        except ValueError as exc:
            raise BrowserToolError(str(exc), tool=tool_name) from exc
        except (PlaywrightError, RuntimeError) as exc:
            raise BrowserToolError(
                "Unable to access browser tab",
                tool=tool_name,
            ) from exc
        return browser, resolved_tab


__all__ = ["BrowserToolContext"]
