"""Tests for Chrome launch policy and stealth init scripts.

These are marker tests — they verify that each critical section exists in the
script string so accidental deletions or regressions are caught early.  They
do NOT execute the JavaScript; runtime behavior is validated via live browser
testing against bot-detection sites.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from browser import BrowserHost
from settings import BrowserToolsConfig


class _FakePlaywright:
    def __init__(self) -> None:
        self.browser = MagicMock()
        self.browser.version = "120.0.0.0"
        self.chromium = MagicMock()
        self.chromium.launch = AsyncMock(return_value=self.browser)
        self.stop = AsyncMock()

    async def start(self) -> "_FakePlaywright":
        return self

    @property
    def launch_options(self) -> dict[str, Any]:
        return self.chromium.launch.await_args.kwargs


async def _launch(monkeypatch: pytest.MonkeyPatch) -> _FakePlaywright:
    monkeypatch.setattr("platform.machine", lambda: "x86_64")
    playwright = _FakePlaywright()
    monkeypatch.setattr("playwright.async_api.async_playwright", lambda: playwright)
    await BrowserHost.start(config=BrowserToolsConfig(), headless=False)
    return playwright


@pytest.fixture
async def anti_bot_script(monkeypatch: pytest.MonkeyPatch) -> str:
    playwright = await _launch(monkeypatch)
    context = MagicMock()
    context.pages = []
    context.set_extra_http_headers = AsyncMock()
    context.add_init_script = AsyncMock()
    playwright.browser.new_context = AsyncMock(return_value=context)
    host = await BrowserHost.start(config=BrowserToolsConfig())
    await host.create_session()
    return context.add_init_script.await_args_list[0].args[0]


@pytest.mark.unit
def test_webdriver_patch_deletes_prototype_property(anti_bot_script: str):
    assert "delete Navigator.prototype.webdriver" in anti_bot_script


@pytest.mark.unit
def test_webdriver_patch_deletes_instance_property(anti_bot_script: str):
    assert "delete navigator.webdriver" in anti_bot_script


@pytest.mark.unit
def test_webdriver_patch_does_not_redefine_property(anti_bot_script: str):
    assert "Object.defineProperty(navigator, 'webdriver'" not in anti_bot_script
    assert "Object.defineProperty(Navigator.prototype, 'webdriver'" not in anti_bot_script


@pytest.mark.unit
def test_webdriver_patch_has_make_native_helper(anti_bot_script: str):
    assert "_makeNative" in anti_bot_script


@pytest.mark.unit
async def test_webrtc_ip_leak_prevention(monkeypatch: pytest.MonkeyPatch):
    playwright = await _launch(monkeypatch)
    assert "--webrtc-ip-handling-policy=disable_non_proxied_udp" in playwright.launch_options["args"]


@pytest.mark.unit
async def test_uses_system_chrome_when_supported(monkeypatch: pytest.MonkeyPatch):
    playwright = await _launch(monkeypatch)
    assert playwright.launch_options["channel"] == "chrome"


@pytest.mark.unit
async def test_drops_enable_automation_flag(monkeypatch: pytest.MonkeyPatch):
    """Playwright's default --enable-automation is removed, not re-added.

    The flag turns on Chrome's automation mode (a bot signal). The old
    --enable-automation=false arg was a no-op — Chromium keys on the flag's
    presence, not its value — so it is dropped in favour of ignore_default_args.
    """
    playwright = await _launch(monkeypatch)
    assert playwright.launch_options["ignore_default_args"] == ["--enable-automation"]
    assert "--enable-automation=false" not in playwright.launch_options["args"]
