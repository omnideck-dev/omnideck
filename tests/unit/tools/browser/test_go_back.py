from __future__ import annotations

import pytest



@pytest.mark.unit
@pytest.mark.asyncio
async def test_go_back_returns_previous_page(browser_tools, fake_browser, page_tab) -> None:
    await fake_browser.navigate("https://example.test/next", tab=page_tab)
    page_tab.page_title, page_tab.body = "Next", "Next body"

    result = await browser_tools.go_back(tab="1")

    assert "https://example.test/start" in result
    assert "Start body" in result
    assert page_tab.render_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_go_back_without_history_still_renders_page(browser_tools, page_tab) -> None:
    result = await browser_tools.go_back(tab="1")

    assert "Start body" in result
