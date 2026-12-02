import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from browser import Browser, BrowserSessionPool
from settings import BrowserToolsConfig
from tests.short_waits import short_wait_fors


class DummyContext:
    def __init__(self, fail_once: bool = False, hang: bool = False) -> None:
        self.closed_calls: int = 0
        self._fail_once = fail_once
        self._hang = hang
        self.pages: list[object] = []

    def on(self, event: str, callback: object) -> None:
        pass

    def remove_listener(self, event: str, callback: object) -> None:
        pass

    async def close(self) -> None:  # type: ignore[override]
        self.closed_calls += 1
        if self._hang:
            await asyncio.sleep(9999)
        if self._fail_once and self.closed_calls == 1:
            from playwright.async_api import Error as PlaywrightError

            raise PlaywrightError("simulated close failure")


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
    """Browser.close should suppress context close errors."""
    ctx = DummyContext(fail_once=True)
    browser = Browser(context=ctx, extra_headers={}, config=BrowserToolsConfig())  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING):
        await browser.close()
    # Warning logged
    assert any("Suppressed exception while closing BrowserContext" in m for m in caplog.text.splitlines())
    # Second close is a no-op
    await browser.close()
    assert ctx.closed_calls == 1  # still only one attempt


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
    browser = Browser(context=ctx, extra_headers={}, config=BrowserToolsConfig())  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING), short_wait_fors(50):
        closing = asyncio.create_task(browser.close())
        done, _ = await asyncio.wait({closing}, timeout=2.0)

    assert done == {closing}

    assert any("Timed out closing BrowserContext" in m for m in caplog.text.splitlines())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_page_timeout(caplog: pytest.LogCaptureFixture) -> None:
    """Browser.close should not hang when a page.close() blocks."""
    hanging_page = DummyPage(hang=True)
    ctx = DummyContext()
    ctx.pages = [hanging_page]  # type: ignore[assignment]
    browser = Browser(context=ctx, extra_headers={}, config=BrowserToolsConfig())  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING), short_wait_fors(50):
        closing = asyncio.create_task(browser.close())
        done, _ = await asyncio.wait({closing}, timeout=2.0)

    assert done == {closing}

    assert any("Timed out closing page" in m for m in caplog.text.splitlines())
    assert ctx.closed_calls == 1
