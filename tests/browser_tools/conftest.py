"""Fixtures for the browser-tools suite.

This suite drives the *real* browser tools (``browse_page``, ``click``,
``fill_field``) against hand-written HTML pages served over HTTP, using a
real headed Chrome. It exists to catch behavior the unit suite can't: the
  unit tests stub Playwright, so the real renderer in ``core/rendering/renderer.py`` never
runs against a real document.

Two design constraints worth calling out:

* Pages are served over **HTTP, not ``file://``**. Chromium gives every
  ``file://`` document an opaque origin, which makes a ``file://`` iframe
  cross-origin to its ``file://`` parent — so ``iframe.contentDocument`` is
  null and the same-origin iframe scenarios become impossible to reproduce.
  Serving over ``http://127.0.0.1:<port>`` gives real same-origin iframes,
  and a second port gives a real cross-origin one.
* The fixture binds a real agent execution and a real ``BrowserRuntime`` whose
  Chromium host is headed and downloads into the test's directory. Every page
  operation goes through the public browser tool functions.

Kept out of the default unit ``testpaths``; run with ``just browser-tools``.
"""

from __future__ import annotations

import contextvars
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AbstractAsyncContextManager, AsyncExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import pytest
from aiohttp import web

from agent_core import AgentCapabilities, ExecutionContext
from events import AgentEvent, ExecutionControl
from browser import (
    EMPTY_BROWSER_PROFILE_ID,
    BrowserHost,
    BrowserProfileStore,
    BrowserRuntime,
    BrowserSessionPool,
)
from tools import new_tab

from ._helpers import long_article_html

FIXTURES_DIR = Path(__file__).parent / "fixtures"


async def _serve() -> tuple[web.AppRunner, str]:
    """Start a fixture server and return its bound origin."""
    app = web.Application()

    async def _attachment(request: web.Request) -> web.Response:
        # Force a browser download via Content-Disposition, regardless of type.
        name = request.query.get("name", "report.bin")
        size = int(request.query.get("size", "2048"))
        return web.Response(
            body=b"x" * size,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Disposition": f'attachment; filename="{name}"',
            },
        )

    async def _long_article(_request: web.Request) -> web.Response:
        return web.Response(text=long_article_html(), content_type="text/html")

    app.router.add_get("/dl/attachment", _attachment)
    app.router.add_get("/long-article", _long_article)
    app.router.add_static("/", str(FIXTURES_DIR))
    runner = web.AppRunner(app)
    await runner.setup()
    # Let the listening socket allocate the port atomically. Finding a free
    # port and closing it first lets another parallel worker claim it.
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
    except BaseException:
        await runner.cleanup()
        raise
    port = runner.addresses[0][1]
    return runner, f"http://127.0.0.1:{port}"


@dataclass(frozen=True)
class Servers:
    """Base URLs for the two fixture origins (same host, different ports)."""

    primary: str
    secondary: str

    def embed(
        self,
        iframe_src: str,
        *,
        on: str | None = None,
        width: str | None = None,
        height: str | None = None,
    ) -> str:
        """URL of a host page on origin *on* that embeds *iframe_src*.

        The generic embed-host fixture reads its iframe ``src`` (and optional
        ``width``/``height``) from the query string at runtime, so a test can
        point the iframe at any origin and size it — the fixture ports are
        ephemeral and can't be baked into a static page. Defaults to embedding
        on the primary origin at a viewport-filling (dominant) size; pass the
        secondary base as *iframe_src*'s origin for a cross-origin embed, or a
        small ``width``/``height`` for a non-dominant one.
        """
        host = on or self.primary
        params: dict[str, str] = {"src": iframe_src}
        if width is not None:
            params["width"] = width
        if height is not None:
            params["height"] = height
        return f"{host}/iframe-widget/host.html?{urlencode(params)}"


@pytest.fixture
async def servers() -> AsyncIterator[Servers]:
    """Serve the fixtures dir on two localhost ports (two origins)."""
    primary_runner, primary_url = await _serve()
    try:
        secondary_runner, secondary_url = await _serve()
        try:
            yield Servers(primary=primary_url, secondary=secondary_url)
        finally:
            await secondary_runner.cleanup()
    finally:
        await primary_runner.cleanup()


def _tab_id_from_output(output: str) -> str:
    """Read the tab ID from the page header returned by a browser tool."""
    _, header_tail = output.split(" | tab=", maxsplit=1)
    return header_tail.split("]", maxsplit=1)[0]


@pytest.fixture
def downloads_dir(tmp_path: Path) -> Path:
    """Return the download directory configured for this test's browser."""
    return tmp_path / "downloads"


class RecordingSink:
    """An event sink that keeps every event the tools publish."""

    def __init__(self) -> None:
        self.events: list[AgentEvent] = []

    def add_event(self, event: AgentEvent) -> None:
        self.events.append(event)

    def subscribe(self, handler: Callable[[AgentEvent], object]) -> None:
        pass

    def unsubscribe(self, handler: Callable[[AgentEvent], object]) -> None:
        pass

    def payloads(self, event_type: str) -> list:
        return [event.payload for event in self.events if event.payload.type == event_type]


@contextmanager
def _entered_in_test_context(loop, manager: AbstractAsyncContextManager) -> Iterator[None]:
    """Enter an async context manager so the context variables it sets reach the test.

    The asyncio plugin runs each async test in a task copied from the main
    context, so only values set there are visible to the test body.
    """
    scope = contextvars.copy_context()
    loop.run_until_complete(loop.create_task(manager.__aenter__(), context=scope))
    tokens = [variable.set(value) for variable, value in scope.items()]
    try:
        yield
    finally:
        for token in reversed(tokens):
            token.var.reset(token)
        loop.run_until_complete(loop.create_task(manager.__aexit__(None, None, None), context=scope))


@pytest.fixture
def events() -> RecordingSink:
    """Events published by the browser tools during the test."""
    return RecordingSink()


@pytest.fixture
def _live_browser(
    event_loop,
    downloads_dir: Path,
    events: RecordingSink,
    tmp_path: Path,
) -> Iterator[None]:
    """Bind a root agent execution whose Browser is a real headed Chrome."""

    async def _start_host() -> BrowserHost:
        return await BrowserHost.start(headless=False, downloads_path=str(downloads_dir))

    runtime = BrowserRuntime(
        BrowserProfileStore(tmp_path / "browser-profiles"),
        BrowserSessionPool(start_host=_start_host),
    )
    execution = ExecutionContext(
        execution_id="browser-tools",
        conversation_id="browser-tools",
        run_id="browser-tools",
        event_sink=events,
        control=ExecutionControl(),
    )
    resources = AsyncExitStack()
    try:
        with execution.bind("browser-tools", AgentCapabilities([])):
            with _entered_in_test_context(
                event_loop,
                runtime.execution(
                    conversation_id=execution.conversation_id,
                    execution_id=execution.execution_id,
                    parent_execution_id=execution.parent_execution_id,
                    execution_resources=resources,
                    conversation_resources=resources,
                    agent_profile_id="browser-tools",
                    browser_profile_id=EMPTY_BROWSER_PROFILE_ID,
                ),
            ):
                yield
    finally:
        event_loop.run_until_complete(resources.aclose())
        event_loop.run_until_complete(runtime.close())


@pytest.fixture
def open_tab(_live_browser: None) -> Callable[[str], Awaitable[str]]:
    """Open a tab through the public tool and return its reported ID."""

    async def _open(url: str) -> str:
        return _tab_id_from_output(await new_tab(url))

    return _open
