"""Shared Playwright process host for isolated Browser sessions."""

from __future__ import annotations

import asyncio
import logging
import platform
from pathlib import Path
from typing import Any

from playwright import async_api
from playwright.async_api import Browser as PlaywrightBrowser
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Playwright

from browser._core._browser import Browser
from settings import BrowserToolsConfig
from browser._core._storage_state import prepare_storage_state
from browser._core._launch import (
    _ANTI_BOT_SCRIPT,
    _OPEN_SHADOW_DOM_SCRIPT,
    _apply_ua_override,
    _chrome_args,
    _chrome_ua_metadata,
    _launch_options,
)

logger = logging.getLogger(__name__)

_LOCALE = "en-US"
_TIMEZONE_ID = "America/Chicago"
_HEADERS = {"Accept-Language": f"{_LOCALE},en;q=0.9"}


class BrowserHost:
    """Own one Playwright driver and Chromium process, but no browsing state."""

    _CLOSE_TIMEOUT_S = 5.0

    def __init__(
        self,
        *,
        pw: Playwright,
        browser: PlaywrightBrowser,
        downloads_dir: str,
        ua_string: str | None,
        ua_metadata: dict[str, Any] | None,
        config: BrowserToolsConfig,
    ) -> None:
        self._pw = pw
        self._browser = browser
        self._downloads_dir = downloads_dir
        self._ua_string = ua_string
        self._ua_metadata = ua_metadata
        self._config = config
        self._closed = False
        self._driver_pid: int | None = None
        try:
            transport = pw._impl_obj._connection._transport
            process = getattr(transport, "_proc", None)
            if process is not None:
                self._driver_pid = process.pid
        except Exception:  # noqa: BLE001
            pass

    @classmethod
    async def start(
        cls,
        *,
        config: BrowserToolsConfig,
        headless: bool = False,
        downloads_path: str | None = None,
    ) -> BrowserHost:
        """Launch Chromium without creating a state-bearing context."""
        resolved_downloads_path = ""
        if downloads_path:
            path = Path(downloads_path).expanduser().resolve()
            path.mkdir(parents=True, exist_ok=True)
            resolved_downloads_path = str(path)

        launch_kwargs = _launch_options(
            headless=headless,
            chrome_args=_chrome_args(None),
            downloads_path=resolved_downloads_path or None,
        )
        pw = await async_api.async_playwright().start()
        try:
            browser = await pw.chromium.launch(**launch_kwargs)
        except Exception:  # noqa: BLE001 - restart the driver after any launch failure
            try:
                await asyncio.wait_for(pw.stop(), timeout=cls._CLOSE_TIMEOUT_S)
            except Exception:  # noqa: BLE001
                pass
            pw = await async_api.async_playwright().start()
            try:
                browser = await pw.chromium.launch(**launch_kwargs)
            except Exception:
                await pw.stop()
                raise

        ua_string: str | None = None
        ua_metadata: dict[str, Any] | None = None
        if platform.machine() != "x86_64":
            ua_string, ua_metadata = _chrome_ua_metadata(browser.version)

        return cls(
            pw=pw,
            browser=browser,
            downloads_dir=resolved_downloads_path,
            ua_string=ua_string,
            ua_metadata=ua_metadata,
            config=config,
        )

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def driver_pid(self) -> int | None:
        return self._driver_pid

    async def create_session(
        self,
        *,
        storage_state: dict[str, Any] | None = None,
    ) -> Browser:
        """Create an isolated, non-persistent Browser context."""
        if self._closed:
            raise RuntimeError("Browser host is closed")
        state = prepare_storage_state(storage_state) if storage_state is not None else None
        context_kwargs: dict[str, Any] = {
            "no_viewport": True,
            "locale": _LOCALE,
            "timezone_id": _TIMEZONE_ID,
            "accept_downloads": True,
            "geolocation": None,
            "permissions": [],
            "java_script_enabled": True,
            "storage_state": state,
        }
        if self._ua_string is not None:
            context_kwargs["user_agent"] = self._ua_string

        context = await self._browser.new_context(**context_kwargs)
        await context.set_extra_http_headers(_HEADERS)
        await context.add_init_script(_ANTI_BOT_SCRIPT)
        await context.add_init_script(_OPEN_SHADOW_DOM_SCRIPT)
        if self._ua_string is not None and self._ua_metadata is not None:
            await _apply_ua_override(context, self._ua_string, self._ua_metadata)

        return Browser(
            context=context,
            extra_headers=dict(_HEADERS),
            downloads_dir=self._downloads_dir,
            config=self._config,
        )

    async def close(self) -> None:
        """Close Chromium and its Playwright driver, once."""
        if self._closed:
            return
        self._closed = True
        try:
            await asyncio.wait_for(self._browser.close(), timeout=self._CLOSE_TIMEOUT_S)
        except Exception:  # noqa: BLE001
            logger.warning("Failed to close Playwright Browser")
        try:
            await asyncio.wait_for(self._pw.stop(), timeout=self._CLOSE_TIMEOUT_S)
        except asyncio.TimeoutError:
            logger.warning("Timed out stopping Playwright driver")
        except PlaywrightError as exc:  # pragma: no cover - defensive
            logger.warning("Suppressed exception while stopping Playwright driver: %s", exc)
        except Exception as exc:  # noqa: BLE001  pragma: no cover - defensive
            logger.warning("Suppressed unexpected exception while stopping Playwright driver: %s", exc)


__all__ = ["BrowserHost"]
