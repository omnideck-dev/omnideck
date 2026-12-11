"""Shared browser doubles for agent-facing browser tool tests."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import pytest

from browser import ActionResult, BrowserToolError, RenderedDocument, ScrollOutcome
from tools import BrowserTools

from tests.unit.tools.browser.support.tools import make_browser_tools


@dataclass
class FakeElement:
    """Resolved element handle carrying only the agent-visible ref."""

    ref: str


@dataclass
class FakeDocument:
    """Document double that records the operations tools delegate to it."""

    refs: set[str] = field(default_factory=set)
    html: str = "<body></body>"
    calls: list[tuple[Any, ...]] = field(default_factory=list)
    failures: dict[str, BaseException] = field(default_factory=dict)
    scroll_outcome: ScrollOutcome = field(default_factory=lambda: ScrollOutcome(moved=True))
    scroll_hook: Callable[[], Awaitable[None]] | None = None
    element_screenshot: bytes = b"element-bytes"

    async def resolve_ref(self, ref: str, *, tool_name: str) -> FakeElement:
        if ref not in self.refs:
            raise BrowserToolError(
                f"Ref {ref} not found. The document may have changed; call browse_page() for fresh refs.",
                tool=tool_name,
            )
        return FakeElement(ref)

    async def _record(self, name: str, *args: Any) -> None:
        self.calls.append((name, *args))
        if name in self.failures:
            raise self.failures[name]

    async def click(self, element: FakeElement) -> None:
        await self._record("click", element.ref)

    async def fill_field(self, element: FakeElement, value: str) -> None:
        await self._record("fill_field", element.ref, value)

    async def press_keys(self, keys: list[str]) -> None:
        await self._record("press_keys", list(keys))

    async def press_and_hold(self, element: FakeElement, *, duration_ms: int) -> None:
        await self._record("press_and_hold", element.ref, duration_ms)

    async def drag(self, source: FakeElement, target: FakeElement) -> None:
        await self._record("drag", source.ref, target.ref)

    async def scroll(self, direction: str, amount: int | None) -> ScrollOutcome:
        await self._record("scroll", direction, amount)
        if self.scroll_hook is not None:
            await self.scroll_hook()
        return self.scroll_outcome

    async def content(self) -> str:
        await self._record("content")
        return self.html

    async def screenshot(self, element: FakeElement) -> bytes:
        await self._record("screenshot", element.ref)
        return self.element_screenshot


class FakeTab:
    """Tab double that renders a fixed document body."""

    def __init__(self, tab_id: int, *, url: str = "about:blank", title: str = "Test Page", body: str = "") -> None:
        self.id = tab_id
        self.url = url
        self.page_title = title
        self.body = body
        self.challenge = None
        self.closed = False
        self.document_double = FakeDocument()
        self.render_count = 0
        self.render_failure: BaseException | None = None
        self.page_screenshot = b"page-bytes"

    async def title(self) -> str:
        return self.page_title

    async def document(self) -> FakeDocument:
        return self.document_double

    async def render_document(self, response: Any = None, **kwargs: Any) -> RenderedDocument:
        del response, kwargs
        self.render_count += 1
        if self.render_failure is not None:
            raise self.render_failure
        return RenderedDocument(
            title=self.page_title,
            url=self.url,
            status_code=200,
            content=self.body,
            viewport={"scroll_top": 0, "viewport_height": 600, "viewport_width": 800, "document_height": 2000},
            truncated=False,
        )

    def is_closed(self) -> bool:
        return self.closed

    async def close(self) -> None:
        self.closed = True

    async def screenshot(self, **kwargs: Any) -> bytes:
        del kwargs
        return self.page_screenshot


class FakeBrowser:
    """Browser double with stable tab IDs and pass-through action coordination."""

    def __init__(self) -> None:
        self._tabs: list[FakeTab] = []
        self._in_navigation: set[int] = set()
        self.history: dict[int, list[tuple[str, str, str]]] = {}
        self.download: Any = None

    def add_tab(self, *, url: str, title: str = "Test Page", body: str = "") -> FakeTab:
        tab = FakeTab(len(self._tabs) + 1, url=url, title=title, body=body)
        self._tabs.append(tab)
        return tab

    def tabs(self) -> list[FakeTab]:
        return [tab for tab in self._tabs if not tab.is_closed()]

    def get_tab(self, tab: Any) -> FakeTab:
        tabs = self.tabs()
        if not tabs:
            raise ValueError("No open tabs; call new_tab(url) first")
        target = int(str(tab).strip())
        for candidate in tabs:
            if candidate.id == target:
                return candidate
        raise ValueError(f"tab={tab!r} not found.")

    async def new_tab(self) -> FakeTab:
        return self.add_tab(url="about:blank")

    async def navigate(self, url: str, *, tab: FakeTab) -> ActionResult:
        if tab.id in self._in_navigation:
            raise BrowserToolError(f"Navigation already in flight on tab={tab.id}.", tool="goto")
        self._in_navigation.add(tab.id)
        try:
            self.history.setdefault(tab.id, []).append((tab.url, tab.page_title, tab.body))
            tab.url = url
            return ActionResult(tab=tab, download=self.download)
        finally:
            self._in_navigation.discard(tab.id)

    async def navigate_back(self, tab: FakeTab) -> ActionResult:
        previous = self.history.get(tab.id)
        if previous:
            tab.url, tab.page_title, tab.body = previous.pop()
        return ActionResult(tab=tab)

    async def coordinate_action(
        self,
        action: Callable[[], Awaitable[Any]],
        *,
        source_tab: FakeTab,
        wait_for_navigation: bool = True,
    ) -> ActionResult:
        del wait_for_navigation
        await action()
        return ActionResult(tab=source_tab, action_ms=1.0)


@pytest.fixture
def fake_browser() -> FakeBrowser:
    """A fresh browser double."""
    return FakeBrowser()


@pytest.fixture
def browser_tools(fake_browser: FakeBrowser, tmp_path) -> BrowserTools:
    """The browser tools bound to the browser double."""
    return make_browser_tools(fake_browser, tmp_path)


@pytest.fixture
def page_tab(fake_browser: FakeBrowser) -> FakeTab:
    """One open tab (tab=1) already showing a page."""
    return fake_browser.add_tab(url="https://example.test/start", title="Start", body="Start body")
