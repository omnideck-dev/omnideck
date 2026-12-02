"""Tests for anti-bot challenge detection."""

from __future__ import annotations

from typing import Any

import pytest
from playwright.async_api import Error as PlaywrightError

from browser import Browser
from tests.unit.browser.fake_devtools import FakeDevToolsContext
from settings import BrowserToolsConfig


class _FakeMainFrame:
    def __init__(self, page: _FakePage, *, interstitial: Any) -> None:
        self.page = page
        self._interstitial = interstitial

    async def evaluate(self, script: str) -> Any:
        if "innerWidth" in script:
            return {"width": 1280, "height": 800}
        if isinstance(self._interstitial, Exception):
            raise self._interstitial
        return self._interstitial


class _FakeResponse:
    def __init__(self, url: str, headers: dict[str, str]) -> None:
        self.url = url
        self.status = 200
        self.headers = headers


class _FakePage:
    def __init__(
        self,
        *,
        interstitial: Any,
        url: str = "https://site.test/x",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.main_frame = _FakeMainFrame(self, interstitial=interstitial)
        self.frames = [self.main_frame]
        self.url = url
        self.context = FakeDevToolsContext()
        self._headers = headers or {}

    def is_closed(self) -> bool:
        return False

    def on(self, _event: str, _callback: Any) -> None:
        return None

    async def goto(self, url: str, **_kwargs: Any) -> _FakeResponse:
        self.url = url
        return _FakeResponse(url, self._headers)

    async def wait_for_load_state(self, *_args: Any, **_kwargs: Any) -> None:
        return None


class _FakeBrowserContext:
    def __init__(self, page: _FakePage) -> None:
        self.pages = [page]

    def on(self, _event: str, _callback: Any) -> None:
        return None


async def _challenge_after_selection(page: _FakePage):
    tab = Browser(_FakeBrowserContext(page), config=BrowserToolsConfig()).get_tab(1)  # type: ignore[arg-type]
    await tab.document()
    return tab.challenge


async def _challenge_after_navigation(headers: dict[str, str]):
    page = _FakePage(interstitial=False, url="https://site.test/start", headers=headers)
    browser = Browser(_FakeBrowserContext(page), config=BrowserToolsConfig())  # type: ignore[arg-type]
    tab = browser.get_tab(1)
    await browser.navigate("https://site.test/next", tab=tab)
    return tab.challenge


@pytest.mark.unit
async def test_detect_returns_cloudflare_for_dom_interstitial() -> None:
    info = await _challenge_after_selection(_FakePage(interstitial=True))
    assert info is not None
    assert info.vendor == "cloudflare"
    assert "fetch_url" in info.banner


@pytest.mark.unit
async def test_detect_returns_none_for_normal_page() -> None:
    assert await _challenge_after_selection(_FakePage(interstitial=False)) is None


@pytest.mark.unit
async def test_detect_swallows_playwright_error() -> None:
    page = _FakePage(interstitial=PlaywrightError("context destroyed"))
    assert await _challenge_after_selection(page) is None


@pytest.mark.unit
async def test_detect_via_url_token_without_dom_markers() -> None:
    page = _FakePage(interstitial=False, url="https://www.site.test/a?__cf_chl_rt_tk=abc123")
    info = await _challenge_after_selection(page)
    assert info is not None
    assert info.vendor == "cloudflare"


@pytest.mark.unit
@pytest.mark.parametrize("value", ["challenge", "CAPTCHA"])
async def test_navigation_detects_cf_mitigated_header(value: str) -> None:
    info = await _challenge_after_navigation({"cf-mitigated": value})
    assert info is not None
    assert info.vendor == "cloudflare"


@pytest.mark.unit
@pytest.mark.parametrize("headers", [{}, {"cf-mitigated": ""}])
async def test_navigation_without_challenge_header_is_not_a_challenge(headers: dict[str, str]) -> None:
    assert await _challenge_after_navigation(headers) is None
