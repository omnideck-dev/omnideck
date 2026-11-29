"""Desktop environment lifecycle management.

The desktop starts automatically with the container via entrypoint.sh.
These functions verify it's running, start it on demand, and notify the UI.
"""

import asyncio
import logging

from events import AgentEvent
from tools._events import DesktopActivePayload, Publish
from tools._desktop._exec import DesktopExecError, DesktopShell

logger = logging.getLogger(__name__)

_STARTUP_TIMEOUT_S = 15
_POLL_INTERVAL_S = 0.5

def _build_desktop_cmd(
    display: str, resolution: str, vnc_port: int, ws_port: int,
) -> str:
    """Build the shell command to start a desktop environment on the given display."""
    return (
        "export DISPLAY=%s;"
        " Xvfb %s -screen 0 %sx24 -ac &"
        " sleep 1;"
        " eval $(dbus-launch --sh-syntax);"
        " export GTK_MODULES=gail:atk-bridge ACCESSIBILITY_ENABLED=1;"
        " startxfce4 &"
        " sleep 2;"
        " xset s off -dpms 2>/dev/null || true;"
        " xsetroot -cursor_name left_ptr 2>/dev/null || true;"
        " x11vnc -display %s -forever -nopw -noshm -listen 0.0.0.0 -rfbport %d -shared -cursor arrow -bg;"
        " websockify --web /usr/share/novnc 0.0.0.0:%d localhost:%d &"
        " echo started"
        % (display, display, resolution, display, vnc_port, ws_port, vnc_port)
    )


class DesktopLifecycle(DesktopShell):
    """Checks, starts and stops the desktop, and shows it to the user."""

    _publish: Publish

    def _notify_ui(self) -> None:
        """Emit DesktopActivePayload to show the noVNC panel in the UI."""
        self._publish(AgentEvent(payload=DesktopActivePayload(
            type="desktop_active",
            resolution=self._config.resolution,
        )))

    async def is_desktop_running(self) -> bool:
        """Check whether the desktop environment is fully running.

        Verifies that Xvfb and x11vnc processes exist AND the X server
        responds to connections (a long-running Xvfb can stop responding
        while the process stays alive).
        """
        try:
            output = await self._run_desktop_cmd(
                "pgrep -x Xvfb > /dev/null"
                " && pgrep -x x11vnc > /dev/null"
                " && xdotool getmouselocation > /dev/null 2>&1"
                " && echo ok || true",
                timeout=5,
            )
            result = output.strip().endswith("ok")
            if not result:
                logger.debug("is_desktop_running: got %r", output.strip())
            return result
        except DesktopExecError as exc:
            logger.debug("is_desktop_running: exec error: %s", exc)
            return False

    async def _are_desktop_processes_alive(self) -> bool:
        """Check if Xvfb and x11vnc processes exist (no X health check)."""
        try:
            output = await self._run_desktop_cmd(
                "pgrep -x Xvfb > /dev/null && pgrep -x x11vnc > /dev/null && echo ok || true",
                timeout=5,
            )
            return output.strip().endswith("ok")
        except DesktopExecError:
            return False

    async def _restart_desktop(self) -> None:
        """Kill stale desktop processes and start fresh."""
        logger.warning("Restarting desktop environment (Xvfb unresponsive)")
        try:
            await self.stop_desktop()
        except DesktopExecError:
            pass
        await self.start_desktop()

    async def ensure_desktop_running(self) -> None:
        """Wait for the desktop environment to be ready and notify the UI.

        The desktop starts automatically with the container. This function
        polls until it's up, then emits a DesktopActivePayload event.
        If Xvfb processes are alive but not responding to X11 connections,
        the desktop is restarted.
        """
        if await self.is_desktop_running():
            self._notify_ui()
            return

        # Processes alive but X not responding → zombie Xvfb, restart it.
        if await self._are_desktop_processes_alive():
            await self._restart_desktop()
            self._notify_ui()
            return

        # Desktop should be starting via entrypoint — just wait for it
        logger.info("Waiting for desktop environment to be ready")
        elapsed = 0.0
        last_error = None
        while elapsed < _STARTUP_TIMEOUT_S:
            await asyncio.sleep(_POLL_INTERVAL_S)
            elapsed += _POLL_INTERVAL_S
            try:
                if await self.is_desktop_running():
                    logger.info("Desktop environment ready after %.1fs", elapsed)
                    self._notify_ui()
                    return
            except DesktopExecError as exc:
                last_error = str(exc)
                logger.debug("Desktop check at %.1fs failed: %s", elapsed, exc)

        msg = "Desktop environment not ready within %ds" % _STARTUP_TIMEOUT_S
        if last_error:
            msg += " (last error: %s)" % last_error
        logger.error(msg)
        raise DesktopExecError(msg)

    def _build_start_desktop_cmd(self) -> str:
        """Build the shell command to start the user's desktop environment."""
        return _build_desktop_cmd(
            display=self._config.user_display,
            resolution=self._config.resolution,
            vnc_port=5900,
            ws_port=6080,
        )

    async def start_desktop(self) -> None:
        """Start the desktop processes if not already running.

        Launches Xvfb, Xfce4, x11vnc, and websockify inside the container,
        then polls until everything is up.

        Raises:
            DesktopExecError: If the container is unreachable or startup fails.
        """
        if await self.is_desktop_running():
            return

        logger.info("Starting desktop environment")
        await self._run_desktop_cmd(self._build_start_desktop_cmd(), user="root")

        # Poll until the processes are up
        elapsed = 0.0
        while elapsed < _STARTUP_TIMEOUT_S:
            await asyncio.sleep(_POLL_INTERVAL_S)
            elapsed += _POLL_INTERVAL_S
            if await self.is_desktop_running():
                logger.info("Desktop environment started after %.1fs", elapsed)
                return

        raise DesktopExecError(
            "Desktop processes did not come up within %ds" % _STARTUP_TIMEOUT_S
        )

    async def stop_desktop(self) -> None:
        """Stop the desktop environment processes in the container."""
        try:
            await self._run_desktop_cmd(
                "pkill -f websockify; pkill -f x11vnc; pkill -f startxfce4; pkill -f Xvfb; true",
                user="root",
            )
            logger.info("Desktop environment stopped")
        except DesktopExecError:
            logger.exception("Failed to stop desktop environment")
            raise
