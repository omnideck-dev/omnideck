"""Tests for the browser inspect_page vision tool."""

from __future__ import annotations

import base64
from unittest.mock import AsyncMock

import pytest

from llm import ProviderError
from browser import BrowserToolError
from tools import inspect_page


@pytest.fixture
def vision(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    generate = AsyncMock(return_value="Mock answer")
    monkeypatch.setattr("providers.vision_generate", generate)
    return generate


def _encoded(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_inspect_page_sends_full_page_screenshot(page_tab, vision) -> None:
    answer = await inspect_page("What is in the header?", tab="1")

    assert answer == "Mock answer"
    vision.assert_awaited_once_with("What is in the header?", _encoded(b"page-bytes"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_inspect_page_ref_mode_sends_element_screenshot(page_tab, vision) -> None:
    page_tab.document_double.refs = {"7"}

    answer = await inspect_page("Describe the hero", mode="ref", ref="7", tab="1")

    assert answer == "Mock answer"
    assert page_tab.document_double.calls == [("screenshot", "7")]
    vision.assert_awaited_once_with("Describe the hero", _encoded(b"element-bytes"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_inspect_page_preserves_provider_error(page_tab, vision) -> None:
    cause = ProviderError("vision-model was retired (status code: 410)")
    vision.side_effect = cause

    with pytest.raises(BrowserToolError) as caught:
        await inspect_page("Describe the page", tab="1")

    assert str(cause) in str(caught.value)
    assert caught.value.tool == "inspect_page"
    assert caught.value.__cause__ is cause


@pytest.mark.unit
@pytest.mark.asyncio
async def test_inspect_page_rejects_empty_answer(page_tab, vision) -> None:
    vision.return_value = ""

    with pytest.raises(BrowserToolError, match="did not return an answer"):
        await inspect_page("Describe the page", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_inspect_page_rejects_blank_prompt() -> None:
    with pytest.raises(BrowserToolError):
        await inspect_page("   ", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_inspect_page_rejects_unknown_mode() -> None:
    with pytest.raises(BrowserToolError, match="mode must be one of"):
        await inspect_page("Describe", mode="thumbnail", tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_inspect_page_requires_navigation(fake_browser, vision) -> None:
    fake_browser.add_tab(url="about:blank")

    with pytest.raises(BrowserToolError):
        await inspect_page("Describe the page", tab="1")
    vision.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("ref", [None, "   "])
async def test_ref_mode_requires_a_ref(page_tab, vision, ref) -> None:
    with pytest.raises(BrowserToolError):
        await inspect_page("prompt", mode="ref", ref=ref, tab="1")
    vision.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_ref_mode_missing_ref(page_tab, vision) -> None:
    with pytest.raises(BrowserToolError, match="Ref 99 not found"):
        await inspect_page("Anything", mode="ref", ref="99", tab="1")
