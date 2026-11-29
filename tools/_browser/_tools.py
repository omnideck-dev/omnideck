"""Every LLM-facing browser tool on one object."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from weakref import WeakKeyDictionary

from browser import Browser, Tab
from providers import VisionModel
from settings import BrowserToolsConfig
from tools._events import Publish

from ._browse import BrowseTools
from ._interactions import InteractionTools, ScrollBudget
from ._navigation import NavigationTools
from ._read import ReadTools
from ._save import SaveTools
from ._scripting import ScriptingTools
from ._select import SelectTools
from ._vision import VisionTools


class BrowserTools(
    NavigationTools, BrowseTools, ReadTools, InteractionTools, SelectTools, VisionTools, ScriptingTools, SaveTools,
):
    """The agent's browser tools.

    Args:
        current_browser: Returns the browser of the agent the current tool call belongs to.
        publish: Sends browser screenshots and the open-tab set to the user.
        vision: The vision model that answers questions about page screenshots.
        home_dir: The virtual computer's home folder, where pages are saved.
        config: The scroll limits.
    """

    def __init__(
        self,
        *,
        current_browser: Callable[[], Awaitable[Browser]],
        publish: Publish,
        vision: VisionModel,
        home_dir: Path,
        config: BrowserToolsConfig,
    ) -> None:
        self._current_browser = current_browser
        self._publish = publish
        self._vision = vision
        self._home_dir = home_dir
        self._config = config
        self._scroll_budgets: WeakKeyDictionary[Tab, ScrollBudget] = WeakKeyDictionary()

    @property
    def tools(self) -> list[Callable[..., Awaitable[str]]]:
        """The browser tools in the order the agent is shown them."""
        return [
            self.goto,
            self.new_tab,
            self.close_tab,
            self.browse_page,
            self.read_page,
            self.click,
            self.press_and_hold,
            self.fill_field,
            self.press_keys,
            self.select_option,
            self.scroll_page,
            self.go_back,
            self.drag,
            self.inspect_page,
            self.execute_javascript,
            self.save_page_content,
        ]
