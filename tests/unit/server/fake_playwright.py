"""An in-memory stand-in for the Playwright driver, installed where the app imports it.

It records what the app asks Chromium to do, so tests can drive the real
browser runtime over HTTP and check what reached the browser.
"""

from __future__ import annotations

import asyncio
import copy
from collections import defaultdict
from collections.abc import Callable

import pytest


class FakeCDPSession:
    """Records every DevTools call. Input calls wait while ``input_gate`` is clear."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict | None]] = []
        self.handlers: dict[str, Callable[[dict], None]] = {}
        self.input_gate = asyncio.Event()
        self.input_gate.set()
        self.held_inputs = 0

    async def send(self, method: str, params: dict | None = None) -> dict:
        if method.startswith("Input.") and not self.input_gate.is_set():
            self.held_inputs += 1
            await self.input_gate.wait()
        self.calls.append((method, params))
        return {}

    def on(self, event: str, handler: Callable[[dict], None]) -> None:
        self.handlers[event] = handler

    async def detach(self) -> None:
        pass

    def inputs(self) -> list[tuple[str, dict]]:
        return [call for call in self.calls if call[0].startswith("Input.")]


class FakePage:
    def __init__(self, context: FakeContext) -> None:
        self.context = context
        self.url = "about:blank"
        self.main_frame = object()
        self.listeners: defaultdict[str, list[Callable]] = defaultdict(list)
        self.cdp_sessions: list[FakeCDPSession] = []
        self.closed = False
        self.title_gate = asyncio.Event()
        self.title_gate.set()
        self.title_requested = asyncio.Event()

    def on(self, event: str, listener: Callable) -> None:
        self.listeners[event].append(listener)

    def remove_listener(self, event: str, listener: Callable) -> None:
        self.listeners[event].remove(listener)

    def emit(self, event: str, payload: object) -> None:
        for listener in list(self.listeners[event]):
            listener(payload)

    def is_closed(self) -> bool:
        return self.closed

    async def title(self) -> str:
        self.title_requested.set()
        await self.title_gate.wait()
        return "Example"

    async def bring_to_front(self) -> None:
        pass

    async def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.emit("close", self)


class FakeContext:
    """One browser context. ``state`` is what a storage-state capture returns."""

    def __init__(self, options: dict) -> None:
        self.options = options
        self.state = copy.deepcopy(options.get("storage_state")) or {"cookies": [], "origins": []}
        self.pages: list[FakePage] = []
        self.listeners: defaultdict[str, list[Callable]] = defaultdict(list)
        self.closed = False

    def on(self, event: str, listener: Callable) -> None:
        self.listeners[event].append(listener)

    def remove_listener(self, event: str, listener: Callable) -> None:
        self.listeners[event].remove(listener)

    async def set_extra_http_headers(self, headers: dict) -> None:
        pass

    async def add_init_script(self, script: str) -> None:
        pass

    async def new_page(self) -> FakePage:
        page = FakePage(self)
        self.pages.append(page)
        for listener in list(self.listeners["page"]):
            listener(page)
        return page

    async def new_cdp_session(self, page: FakePage) -> FakeCDPSession:
        session = FakeCDPSession()
        page.cdp_sessions.append(session)
        return session

    async def storage_state(self, *, indexed_db: bool = False) -> dict:
        return copy.deepcopy(self.state)

    async def close(self) -> None:
        self.closed = True


class FakeChromium:
    def __init__(self, playwright: FakePlaywright) -> None:
        self._playwright = playwright

    async def launch(self, **options) -> FakeBrowser:
        return FakeBrowser(self._playwright)


class FakeBrowser:
    version = "120.0.0.0"

    def __init__(self, playwright: FakePlaywright) -> None:
        self._playwright = playwright

    async def new_context(self, **options) -> FakeContext:
        context = FakeContext(options)
        self._playwright.contexts.append(context)
        return context

    async def close(self) -> None:
        pass


class FakePlaywright:
    """The driver. ``contexts`` lists every browser context the app opened, oldest first."""

    def __init__(self) -> None:
        self.chromium = FakeChromium(self)
        self.contexts: list[FakeContext] = []

    async def start(self) -> FakePlaywright:
        return self

    async def stop(self) -> None:
        pass


def install_fake_playwright(monkeypatch: pytest.MonkeyPatch) -> FakePlaywright:
    """Make the app's Chromium launches open this fake instead."""
    playwright = FakePlaywright()
    monkeypatch.setattr("playwright.async_api.async_playwright", lambda: playwright)
    return playwright


async def eventually(predicate: Callable[[], bool], timeout: float = 2) -> None:
    """Wait until ``predicate`` holds, yielding to the app between checks."""
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.005)
