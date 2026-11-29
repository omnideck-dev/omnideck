"""Unit tests for the press_and_hold browser interaction tool."""

from __future__ import annotations

import pytest
from playwright.async_api import Error as PlaywrightError

from browser import BrowserToolError


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("failure_stage", ["action", "render"])
async def test_press_and_hold_preserves_playwright_error(browser_tools, page_tab, failure_stage) -> None:
    page_tab.document_double.refs = {"1"}
    if failure_stage == "action":
        cause = PlaywrightError("Element is not attached to the DOM")
        page_tab.document_double.failures["press_and_hold"] = cause
    else:
        cause = PlaywrightError("Target page has been closed")
        page_tab.render_failure = cause

    with pytest.raises(BrowserToolError) as caught:
        await browser_tools.press_and_hold("1", duration_ms=3000, tab="1")

    assert str(cause) in str(caught.value)
    assert caught.value.tool == "press_and_hold"
    assert caught.value.details == {"ref": "1", "duration_ms": 3000}
    assert caught.value.__cause__ is cause


@pytest.mark.unit
@pytest.mark.asyncio
async def test_press_and_hold_returns_rendered_page(browser_tools, page_tab) -> None:
    page_tab.document_double.refs = {"1"}

    result = await browser_tools.press_and_hold("1", duration_ms=3000, tab="1")

    assert "[Page:" in result
    assert page_tab.render_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_press_and_hold_empty_ref(browser_tools, page_tab) -> None:
    with pytest.raises(BrowserToolError, match="non-empty"):
        await browser_tools.press_and_hold("   ", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_press_and_hold_about_blank(browser_tools, fake_browser) -> None:
    fake_browser.add_tab(url="about:blank")

    with pytest.raises(BrowserToolError, match="Navigate"):
        await browser_tools.press_and_hold("1", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_press_and_hold_not_found(browser_tools, page_tab) -> None:
    with pytest.raises(BrowserToolError):
        await browser_tools.press_and_hold("99", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(("requested", "held"), [(100, 500), (99999, 10000), (5000, 5000)])
async def test_press_and_hold_duration_clamped(browser_tools, page_tab, requested, held) -> None:
    page_tab.document_double.refs = {"1"}

    await browser_tools.press_and_hold("1", duration_ms=requested, tab="1")

    assert page_tab.document_double.calls == [("press_and_hold", "1", held)]
