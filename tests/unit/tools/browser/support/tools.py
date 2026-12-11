"""Build the browser tools over a browser double."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from events import AgentEvent
from settings import BrowserToolsConfig
from tools import BrowserTools

from tests.unit.tools.vision_support import VisionProvider, vision_model

SCROLL_LIMITS = BrowserToolsConfig(scroll_warn_threshold=3, scroll_hard_limit=5)


def make_browser_tools(
    browser: Any,
    tmp_path: Path,
    *,
    vision: VisionProvider | None = None,
    published: list[AgentEvent] | None = None,
) -> BrowserTools:
    async def current_browser() -> Any:
        return browser

    events = [] if published is None else published
    return BrowserTools(
        current_browser=current_browser, publish=events.append,
        vision=vision_model(tmp_path, vision or VisionProvider()), home_dir=tmp_path / "home", config=SCROLL_LIMITS,
    )
