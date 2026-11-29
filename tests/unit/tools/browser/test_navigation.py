"""Unit tests for goto / new_tab / close_tab."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest

from browser import BrowserToolError

from tests.unit.tools.browser.support.tools import make_browser_tools


def _urls(fake_browser) -> list[str]:
    return [tab.url for tab in fake_browser.tabs()]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_goto_errors_when_no_tabs(browser_tools, fake_browser) -> None:
    with pytest.raises(BrowserToolError, match="No open tabs"):
        await browser_tools.goto("https://example.com", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_goto_navigates_existing_tab(browser_tools, fake_browser) -> None:
    await browser_tools.new_tab("https://example.com")
    await browser_tools.goto("https://other.com", tab="1")

    assert _urls(fake_browser) == ["https://other.com"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_goto_with_tab_arg(browser_tools, fake_browser) -> None:
    await browser_tools.new_tab("https://a.com")
    await browser_tools.new_tab("https://b.com")
    await browser_tools.goto("https://navigated.com", tab="1")

    assert _urls(fake_browser) == ["https://navigated.com", "https://b.com"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_goto_unknown_tab_errors(browser_tools, fake_browser) -> None:
    await browser_tools.new_tab("https://a.com")

    with pytest.raises(BrowserToolError, match="tab='99' not found"):
        await browser_tools.goto("https://c.com", tab="99")


@dataclass
class _Download:
    path: str
    content_type: str
    size_bytes: int
    filename: str


@pytest.mark.unit
@pytest.mark.asyncio
async def test_goto_reports_download_instead_of_page(browser_tools, fake_browser) -> None:
    await browser_tools.new_tab("https://a.com")
    fake_browser.download = _Download("/home/computron/test.pdf", "application/pdf", 13, "test.pdf")

    output = await browser_tools.goto("https://example.com/test.pdf", tab="1")

    assert "test.pdf" in output
    assert "/home/computron/test.pdf" in output
    assert "application/pdf" in output


@pytest.mark.unit
@pytest.mark.asyncio
async def test_new_tab_opens_new(browser_tools, fake_browser) -> None:
    await browser_tools.new_tab("https://a.com")
    out = await browser_tools.new_tab("https://b.com")

    assert len(fake_browser.tabs()) == 2
    assert "tab=2" in out


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_tab_removes_tab(browser_tools, fake_browser) -> None:
    await browser_tools.new_tab("https://a.com")
    await browser_tools.new_tab("https://b.com")

    output = await browser_tools.close_tab(tab="1")

    assert output == "Closed tab=1."
    assert _urls(fake_browser) == ["https://b.com"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_tab_id_not_reused(browser_tools, fake_browser) -> None:
    await browser_tools.new_tab("https://a.com")
    await browser_tools.new_tab("https://b.com")
    await browser_tools.close_tab(tab="1")

    output = await browser_tools.new_tab("https://c.com")

    assert "tab=3" in output


@pytest.mark.unit
@pytest.mark.asyncio
async def test_close_tab_errors_when_unknown(browser_tools, fake_browser) -> None:
    await browser_tools.new_tab("https://a.com")

    with pytest.raises(BrowserToolError, match="not found"):
        await browser_tools.close_tab(tab="42")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_parallel_goto_on_different_tabs_both_succeed(browser_tools, fake_browser) -> None:
    """Concurrent goto calls on different tabs each land on their own tab."""
    await browser_tools.new_tab("https://a.com")
    await browser_tools.new_tab("https://b.com")

    a_out, b_out = await asyncio.gather(
        browser_tools.goto("https://navigated-a.com", tab="1"),
        browser_tools.goto("https://navigated-b.com", tab="2"),
    )

    assert _urls(fake_browser) == ["https://navigated-a.com", "https://navigated-b.com"]
    assert "tab=1" in a_out and "navigated-a.com" in a_out
    assert "tab=2" in b_out and "navigated-b.com" in b_out


@pytest.mark.unit
@pytest.mark.asyncio
async def test_goto_publishes_screenshot_of_the_tab(fake_browser, tmp_path) -> None:
    published = []
    tools = make_browser_tools(fake_browser, tmp_path, published=published)
    await tools.new_tab("https://a.com")
    await tools.goto("https://b.com", tab="1")

    assert [event.payload.type for event in published] == ["browser_screenshot", "browser_screenshot"]
    assert published[-1].payload.url == "https://b.com"
    assert published[-1].payload.open_tab_ids == [1]
