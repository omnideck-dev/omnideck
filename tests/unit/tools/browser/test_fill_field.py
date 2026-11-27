"""Unit tests for the fill_field browser interaction tool."""

from __future__ import annotations

import pytest
from playwright.async_api import Error as PlaywrightError

from browser import BrowserToolError
from tools import fill_field


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fill_field_types_value_into_ref(page_tab) -> None:
    page_tab.document_double.refs = {"1"}

    result = await fill_field("1", "user@example.com", tab="1")

    assert page_tab.document_double.calls == [("fill_field", "1", "user@example.com")]
    assert "[Page:" in result
    assert page_tab.render_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(("value", "typed"), [(None, ""), (42, "42"), (True, "True")])
async def test_fill_field_converts_value_to_text(page_tab, value, typed) -> None:
    page_tab.document_double.refs = {"1"}

    await fill_field("1", value, tab="1")

    assert page_tab.document_double.calls == [("fill_field", "1", typed)]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fill_field_requires_non_empty_ref(page_tab) -> None:
    with pytest.raises(BrowserToolError):
        await fill_field("   ", "value", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fill_field_wraps_playwright_error(page_tab) -> None:
    page_tab.document_double.refs = {"1"}
    cause = PlaywrightError("detached")
    page_tab.document_double.failures["fill_field"] = cause

    with pytest.raises(BrowserToolError) as caught:
        await fill_field("1", "x", tab="1")

    assert caught.value.details == {"ref": "1"}
    assert caught.value.__cause__ is cause
