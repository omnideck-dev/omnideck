"""Screenshot capture from the desktop environment."""

import logging
from pathlib import Path

from tools._desktop._exec import DesktopExecError, DesktopShell

logger = logging.getLogger(__name__)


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
        screenshot_path = "/tmp/.desktop_screenshot_%s.png" % safe_display

        try:
            await self._run_desktop_cmd("scrot -o -p %s" % screenshot_path)
        except DesktopExecError as exc:
            msg = "Screenshot capture failed: %s" % exc
            logger.error(msg)
            raise RuntimeError(msg) from exc

        path = Path(screenshot_path)
        if not path.exists():
            msg = "Screenshot file not found at %s" % screenshot_path
            raise RuntimeError(msg)

        data = path.read_bytes()
        path.unlink(missing_ok=True)
        return data
