"""Tests for the process-only Browser host/session boundary."""

from unittest.mock import AsyncMock, MagicMock

from browser import BrowserHost
from tests.unit.tools.browser.support.playwright_stubs import EventEmitterStub
from settings import BrowserToolsConfig


class _Context(EventEmitterStub):
    def __init__(self) -> None:
        super().__init__()
        self.pages = []
        self.set_extra_http_headers = AsyncMock()
        self.add_init_script = AsyncMock()
        self.close = AsyncMock()
        self.storage_state = AsyncMock(return_value={"cookies": [], "origins": []})


def _host(context: _Context) -> tuple[BrowserHost, MagicMock, MagicMock]:
    playwright = MagicMock()
    playwright.stop = AsyncMock()
    browser = MagicMock()
    browser.new_context = AsyncMock(return_value=context)
    browser.close = AsyncMock()
    host = BrowserHost(
        pw=playwright,
        browser=browser,
        downloads_dir="/tmp/downloads",
        ua_string=None,
        ua_metadata=None,
        config=BrowserToolsConfig(),
    )
    return host, playwright, browser


async def test_host_creates_isolated_session_from_supplied_state() -> None:
    context = _Context()
    host, _playwright, browser = _host(context)
    state = {"cookies": [{"name": "session", "value": "one"}], "origins": []}

    session = await host.create_session(storage_state=state)

    assert await session.capture_storage_state() == context.storage_state.return_value
    browser.new_context.assert_awaited_once_with(
        no_viewport=True,
        locale="en-US",
        timezone_id="America/Chicago",
        accept_downloads=True,
        geolocation=None,
        permissions=[],
        java_script_enabled=True,
        user_agent=None,
        storage_state=state,
    )


async def test_host_and_session_have_independent_lifetimes() -> None:
    context = _Context()
    host, playwright, browser = _host(context)
    session = await host.create_session()

    await session.close_session()
    context.close.assert_awaited_once()
    browser.close.assert_not_awaited()

    await host.close()
    browser.close.assert_awaited_once()
    playwright.stop.assert_awaited_once()
