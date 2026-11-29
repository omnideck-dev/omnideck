from __future__ import annotations

import pytest

from browser import BrowserToolError


@pytest.mark.unit
@pytest.mark.asyncio
async def test_drag_delegates_source_and_target(browser_tools, page_tab) -> None:
    page_tab.document_double.refs = {"1", "2"}

    result = await browser_tools.drag("1", "2", tab="1")

    assert page_tab.document_double.calls == [("drag", "1", "2")]
    assert "[Page:" in result
    assert page_tab.render_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(("source", "target"), [("", "1"), ("1", "")])
async def test_drag_rejects_empty_refs(browser_tools, page_tab, source, target) -> None:
    page_tab.document_double.refs = {"1"}

    with pytest.raises(BrowserToolError):
        await browser_tools.drag(source, target, tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_drag_target_not_found(browser_tools, page_tab) -> None:
    page_tab.document_double.refs = {"1"}

    with pytest.raises(BrowserToolError, match="Ref 99 not found"):
        await browser_tools.drag("1", "99", tab="1")
