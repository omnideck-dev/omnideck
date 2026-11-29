import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from browser import Browser, BrowserSessionPool
from settings import BrowserToolsConfig


class DummyContext:
    def __init__(self, fail_once: bool = False, hang: bool = False) -> None:
        self._closed_calls: int = 0
        self._fail_once = fail_once
        self._hang = hang
        self.pages: list[object] = []

    def on(self, event: str, callback: object) -> None:
        pass

    def remove_listener(self, event: str, callback: object) -> None:
        pass

    async def close(self) -> None:  # type: ignore[override]
        self._closed_calls += 1
        if self._hang:
            await asyncio.sleep(9999)
        if self._fail_once and self._closed_calls == 1:
            from playwright.async_api import Error as PlaywrightError

            raise PlaywrightError("simulated close failure")


class DummyPW:
    def __init__(self, fail: bool = False, hang: bool = False) -> None:
        self.stopped: bool = False
        self._fail = fail
        self._hang = hang

    async def stop(self) -> None:  # type: ignore[override]
        if self._hang:
            await asyncio.sleep(9999)
        self.stopped = True
        if self._fail:
            from playwright.async_api import Error as PlaywrightError

            raise PlaywrightError("simulated stop failure")


class DummyPage:
    """Fake page that can simulate a hanging close."""

    def __init__(self, url: str = "https://example.com", hang: bool = False) -> None:
        self.url = url
        self._closed = False
        self._hang = hang

    def is_closed(self) -> bool:
        return self._closed

    def on(self, event: str, callback: object) -> None:
        pass

    async def close(self) -> None:
        if self._hang:
            await asyncio.sleep(9999)
        self._closed = True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_swallows_context_exception(caplog: pytest.LogCaptureFixture) -> None:
    """Browser.close should suppress context close errors and still attempt driver stop."""
    ctx = DummyContext(fail_once=True)
    pw = DummyPW()
    browser = Browser(context=ctx, extra_headers={}, pw=pw, config=BrowserToolsConfig())  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING):
        await browser.close()
    # Warning logged
    assert any("Suppressed exception while closing BrowserContext" in m for m in caplog.text.splitlines())
    # stop called
    assert pw.stopped is True
    # Second close is a no-op
    await browser.close()
    assert ctx._closed_calls == 1  # still only one attempt


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_swallows_driver_exception(caplog: pytest.LogCaptureFixture) -> None:
    """Browser.close should suppress driver stop errors."""
    ctx = DummyContext()
    pw = DummyPW(fail=True)
    browser = Browser(context=ctx, extra_headers={}, pw=pw, config=BrowserToolsConfig())  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING):
        await browser.close()
    assert any("Suppressed exception while stopping Playwright driver" in m for m in caplog.text.splitlines())
    # context closed exactly once
    assert ctx._closed_calls == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_browser_function_idempotent() -> None:
    """BrowserSessionPool.close should be safe without a running host."""
    pool = BrowserSessionPool(start_host=AsyncMock(side_effect=AssertionError("no host expected")))
    await pool.close()

    host = MagicMock()
    host.close = AsyncMock()
    host.create_session = AsyncMock(return_value=MagicMock(close_session=AsyncMock()))
    pool = BrowserSessionPool(start_host=AsyncMock(return_value=host))
    await pool.get_or_create("session")
    await pool.close()
    host.close.assert_awaited_once()
    await pool.close()
    host.close.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_timeout(caplog: pytest.LogCaptureFixture) -> None:
    """Browser.close should not hang when context.close() blocks indefinitely."""
    ctx = DummyContext(hang=True)
    pw = DummyPW()
    browser = Browser(context=ctx, extra_headers={}, pw=pw, config=BrowserToolsConfig())  # type: ignore[arg-type]
    # Shorten timeouts so the test is fast.
    browser._CONTEXT_CLOSE_TIMEOUT_S = 0.1  # type: ignore[attr-defined]

    with caplog.at_level(logging.WARNING):
        await asyncio.wait_for(browser.close(), timeout=2.0)

    assert any("Timed out closing BrowserContext" in m for m in caplog.text.splitlines())
    # Driver stop should still have been called.
    assert pw.stopped is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_page_timeout(caplog: pytest.LogCaptureFixture) -> None:
    """Browser.close should not hang when a page.close() blocks."""
    hanging_page = DummyPage(hang=True)
    ctx = DummyContext()
    ctx.pages = [hanging_page]  # type: ignore[assignment]
    pw = DummyPW()
    browser = Browser(context=ctx, extra_headers={}, pw=pw, config=BrowserToolsConfig())  # type: ignore[arg-type]
    browser._PAGE_CLOSE_TIMEOUT_S = 0.1  # type: ignore[attr-defined]

    with caplog.at_level(logging.WARNING):
        await asyncio.wait_for(browser.close(), timeout=2.0)

    assert any("Timed out closing page" in m for m in caplog.text.splitlines())
    # Context and driver still closed.
    assert ctx._closed_calls == 1
    assert pw.stopped is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_driver_timeout(caplog: pytest.LogCaptureFixture) -> None:
    """Browser.close should not hang when pw.stop() blocks."""
    ctx = DummyContext()
    pw = DummyPW(hang=True)
    browser = Browser(context=ctx, extra_headers={}, pw=pw, config=BrowserToolsConfig())  # type: ignore[arg-type]
    browser._PW_STOP_TIMEOUT_S = 0.1  # type: ignore[attr-defined]

    with caplog.at_level(logging.WARNING):
        await asyncio.wait_for(browser.close(), timeout=2.0)

    assert any("Timed out stopping Playwright driver" in m for m in caplog.text.splitlines())
    assert ctx._closed_calls == 1
