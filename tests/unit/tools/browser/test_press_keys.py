from __future__ import annotations

import pytest

from browser import BrowserToolError


@pytest.mark.unit
@pytest.mark.asyncio
async def test_press_keys_delegates_and_renders(browser_tools, page_tab) -> None:
    result = await browser_tools.press_keys(["Enter"], tab="1")

    assert page_tab.document_double.calls == [("press_keys", ["Enter"])]
    assert "[Page:" in result
    assert page_tab.render_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_press_keys_rejects_empty_list(browser_tools) -> None:
    with pytest.raises(BrowserToolError):
        await browser_tools.press_keys([], tab="1")
