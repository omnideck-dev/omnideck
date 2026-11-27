from __future__ import annotations

import asyncio

import pytest

from browser import BrowserToolError, ScrollOutcome
from settings import load_config
from tools import scroll_page


def _limits() -> tuple[int, int]:
    browser_config = load_config().tools.browser
    return browser_config.scroll_warn_threshold, browser_config.scroll_hard_limit


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_page_delegates_and_renders(page_tab) -> None:
    result = await scroll_page("down", tab="1")

    assert page_tab.document_double.calls == [("scroll", "down", None)]
    assert "[Page:" in result
    assert "Viewport:" in result
    assert page_tab.render_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_page_invalid_direction() -> None:
    with pytest.raises(BrowserToolError):
        await scroll_page("", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_budget_warns_from_threshold(page_tab) -> None:
    warn, _hard = _limits()
    results = [await scroll_page("down", tab="1") for _ in range(warn)]

    assert "SCROLL WARNING" not in results[-2]
    assert "SCROLL WARNING" in results[-1]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_budget_hard_limit_raises(page_tab) -> None:
    _warn, hard = _limits()
    for _ in range(hard):
        await scroll_page("down", tab="1")

    with pytest.raises(BrowserToolError, match="Scroll limit reached"):
        await scroll_page("down", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_budget_survives_separate_tool_tasks(page_tab) -> None:
    _warn, hard = _limits()
    for _ in range(hard):
        (result,) = await asyncio.gather(scroll_page("down", tab="1"))

    assert "SCROLL WARNING" in result
    with pytest.raises(BrowserToolError, match="Scroll limit reached"):
        await asyncio.gather(scroll_page("down", tab="1"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_budget_reserves_parallel_calls(page_tab) -> None:
    _warn, hard = _limits()
    results = await asyncio.gather(
        *(scroll_page("down", tab="1") for _ in range(hard + 2)),
        return_exceptions=True,
    )

    assert sum(isinstance(result, BrowserToolError) for result in results) == 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_cancelled_scroll_releases_budget_reservation(page_tab) -> None:
    _warn, hard = _limits()
    started = asyncio.Event()

    async def block() -> None:
        started.set()
        await asyncio.Future()

    page_tab.document_double.scroll_hook = block
    task = asyncio.create_task(scroll_page("down", tab="1"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    page_tab.document_double.scroll_hook = None
    for _ in range(hard):
        await scroll_page("down", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_budget_resets_on_url_change(page_tab) -> None:
    _warn, hard = _limits()
    for _ in range(hard - 1):
        await scroll_page("down", tab="1")

    page_tab.url = "https://example.test/page2"
    result = await scroll_page("down", tab="1")

    assert "SCROLL WARNING" not in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_modal_blocked_scroll_does_not_consume_budget(page_tab) -> None:
    _warn, hard = _limits()
    page_tab.document_double.scroll_outcome = ScrollOutcome(moved=False, blocked_by_modal=True)

    for _ in range(hard + 1):
        result = await scroll_page("down", tab="1")

    assert "blocked by an open modal dialog" in result
    assert "SCROLL WARNING" not in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_unchanged_scroll_explains_noop_without_consuming_budget(page_tab) -> None:
    _warn, hard = _limits()
    page_tab.document_double.scroll_outcome = ScrollOutcome(moved=False)

    for _ in range(hard + 1):
        result = await scroll_page("down", tab="1")

    assert "requested scroll did not move" in result
    assert "browse_page(full_page=True)" in result
    assert "SCROLL WARNING" not in result
