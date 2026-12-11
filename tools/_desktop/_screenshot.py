"""Screenshot capture from the desktop environment."""

import asyncio
import logging
from pathlib import Path

from tools._desktop._exec import DesktopExecError, DesktopShell

logger = logging.getLogger(__name__)


def _take_file(path: Path) -> bytes:
    data = path.read_bytes()
    path.unlink(missing_ok=True)
    return data


class DesktopScreenshot(DesktopShell):
    """Captures screenshots of the desktop."""

    async def capture_screenshot(self) -> bytes:
        """Capture a screenshot of the desktop and return raw PNG bytes.

        Uses a per-display filename to avoid collisions between parallel agents.

        Returns:
            Raw PNG image bytes.

        Raises:
            RuntimeError: If the screenshot capture fails.
        """
        safe_display = self._config.user_display.replace(":", "")
        screenshot_path = f"/tmp/.desktop_screenshot_{safe_display}.png"

        try:
            await self._run_desktop_cmd(f"scrot -o -p {screenshot_path}")
        except DesktopExecError as exc:
            msg = f"Screenshot capture failed: {exc}"
            logger.error(msg)
            raise RuntimeError(msg) from exc

        try:
            return await asyncio.to_thread(_take_file, Path(screenshot_path))
        except FileNotFoundError as exc:
            msg = f"Screenshot file not found at {screenshot_path}"
            raise RuntimeError(msg) from exc
