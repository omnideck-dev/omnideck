"""Low-level subprocess execution helper for desktop commands."""

import asyncio
import logging
import shlex

from settings import DesktopConfig

logger = logging.getLogger(__name__)

class DesktopExecError(Exception):
    """Raised when a desktop command fails."""


_DEFAULT_TIMEOUT_S = 30.0


class DesktopShell:
    """Runs shell commands on the user's desktop display."""

    _config: DesktopConfig

    async def _run_desktop_cmd(
        self,
        cmd: str,
        *,
        user: str | None = None,
        timeout: float = _DEFAULT_TIMEOUT_S,
    ) -> str:
        """Run a command locally with DISPLAY set.

        Args:
            cmd: Shell command to execute.
            user: Run as this user. "root" uses sudo.
            timeout: Max seconds to wait for the command.

        Returns:
            Combined stdout/stderr output.

        Raises:
            DesktopExecError: If the command fails or times out.
        """
        inner_cmd = "export DISPLAY=%s; %s" % (self._config.user_display, cmd)
        if user == "root":
            shell_cmd = "sudo -n bash -c %s" % shlex.quote(inner_cmd)
        else:
            shell_cmd = "bash -c %s" % shlex.quote(inner_cmd)

        try:
            proc = await asyncio.create_subprocess_shell(
                shell_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(),
                timeout=timeout,
            )
        except TimeoutError:
            logger.error("Desktop command timed out after %ss: %s", timeout, cmd)
            raise DesktopExecError(
                "Desktop command timed out after %ss: %s" % (timeout, cmd),
            )
        except Exception as exc:
            logger.exception("Desktop command failed: %s", cmd)
            raise DesktopExecError("Desktop command failed: %s" % exc) from exc

        output = (stdout or b"").decode("utf-8", errors="replace")
        if stderr:
            output += (stderr).decode("utf-8", errors="replace")

        if proc.returncode != 0:
            logger.warning(
                "Desktop command exited %d: %s — output: %s",
                proc.returncode, cmd, output.strip(),
            )

        return output
