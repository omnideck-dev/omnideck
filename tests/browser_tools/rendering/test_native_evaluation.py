"""Native evaluation preserves document identity, scope, and cancellation."""

import asyncio

import pytest
from playwright.async_api import Error as PlaywrightError

from browser import BrowserHost, Document, Tab
from settings import BrowserToolsConfig


async def _start(*, config, headless, storage_state=None):
    host = await BrowserHost.start(config=config, headless=headless)
    return await host.create_session(storage_state=storage_state, close_host_with_browser=True)


@pytest.fixture
async def native_tab(servers):
    browser = await _start(config=BrowserToolsConfig(), headless=True)
    try:
        tab = await browser.new_tab()
        await browser.navigate(f"{servers.primary}/article/article.html", tab=tab)
        document = await tab.document()
        await document.evaluate("() => { window.eval = () => { throw new Error('eval is disabled'); }; }")
        yield tab
    finally:
        await browser.close()


async def _document(tab: Tab) -> Document:
    return await tab.document()


async def test_native_evaluation_has_fresh_lexical_scope_and_preserves_promises(native_tab):
    document = await _document(native_tab)
    assert await document.evaluate("const temporary = 1; temporary") == 1
    assert await document.evaluate("const temporary = 2; temporary") == 2
    assert await document.evaluate("let temporary = 3; temporary") == 3
    assert await document.evaluate("typeof temporary") == "undefined"
    with pytest.raises(PlaywrightError, match="ReferenceError"):
        await document.evaluate("/* retained directive */ 'use strict'; accidentalGlobal = 1")
    assert await document.evaluate("typeof accidentalGlobal") == "undefined"
    assert await document.evaluate("async value => { await Promise.resolve(); return value; }", {"n": 4}) == {
        "n": 4
    }
    assert await document.evaluate("Promise.resolve({n: 5})") == {"n": 5}
    assert await document.evaluate("Promise.resolve(() => { window.accidentalCall = true; })") is None
    assert await document.evaluate("window.accidentalCall === undefined") is True
    assert (
        await document.evaluate(
            "Array.from(document.documentElement.attributes).some(a => a.name.startsWith('data-omnideck-context-'))"
        )
        is False
    )


async def test_native_evaluation_infinite_loop_cancellation_is_bounded(native_tab):
    document = await _document(native_tab)
    session = await native_tab.devtools_session()
    started = asyncio.get_running_loop().time()
    try:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(document.evaluate("while (true) {}"), timeout=0.1)
        assert asyncio.get_running_loop().time() - started < 1.5
    finally:
        await asyncio.wait_for(session.send("Runtime.terminateExecution"), timeout=2)
        await session.detach()
