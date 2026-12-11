from __future__ import annotations

import pytest
from playwright.async_api import Error as PlaywrightError



@pytest.mark.unit
@pytest.mark.asyncio
async def test_click_by_ref_returns_rendered_page(browser_tools, page_tab) -> None:
    page_tab.document_double.refs = {"1"}

    result = await browser_tools.click("1", tab="1")

    assert page_tab.document_double.calls == [("click", "1")]
    assert "[Page:" in result
    assert "https://example.test/start" in result
    assert "Start body" in result
    assert page_tab.render_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_click_ref_not_found_is_returned_as_text(browser_tools, page_tab) -> None:
    result = await browser_tools.click("99", tab="1")

    assert "Ref 99 not found" in result
    assert page_tab.document_double.calls == []


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("failure_stage", ["action", "render"])
async def test_click_preserves_playwright_error(browser_tools, page_tab, failure_stage) -> None:
    page_tab.document_double.refs = {"1"}
    if failure_stage == "action":
        cause = PlaywrightError("Element is not attached to the DOM")
        page_tab.document_double.failures["click"] = cause
    else:
        cause = PlaywrightError("Target page has been closed")
        page_tab.render_failure = cause

    result = await browser_tools.click("1", tab="1")

    assert result.startswith("[click] Failed to complete click operation:")
    assert str(cause) in result
