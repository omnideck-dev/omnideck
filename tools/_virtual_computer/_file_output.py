"""Tool for reading a file and sending it to the UI."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
from pathlib import Path

from events import AgentEvent, FileOutputPayload, Publish

logger = logging.getLogger(__name__)


class _NotSendableError(Exception):
    pass


def _sendable_size(file_path: Path, home_dir: Path) -> int:
    if not file_path.exists():
        raise _NotSendableError(f"File not found: {file_path}")
    if not file_path.is_file():
        raise _NotSendableError(f"Path is not a file: {file_path}")
    home = home_dir.resolve()
    if not file_path.resolve().is_relative_to(home):
        raise _NotSendableError(
            f"File must live under {home} to be sent to the UI; got {file_path}. "
            "Write or copy the file into the home directory first."
        )
    return file_path.stat().st_size


class SendFileTool:
    """The tool that sends a file from the virtual computer home folder to the user."""

    _home_dir: Path
    _publish: Publish

    async def send_file(self, path: str) -> dict[str, str]:
        """Send a file to the user. Use this whenever the user should receive a file.

        The file MUST live under the virtual computer's home directory
        (``/home/omnideck`` by default) — only paths under that directory are
        served to the UI. Files in ``/tmp`` or other locations cannot be sent;
        write or copy them into the home directory first.

        Args:
            path: Absolute path to the file, under the home directory.

        Returns:
            Dict with ``status`` and ``message``.
        """
        file_path = Path(path)

        try:
            file_size = await asyncio.to_thread(_sendable_size, file_path, self._home_dir)
            content_type, _ = mimetypes.guess_type(file_path.name)
            if content_type is None:
                content_type = "application/octet-stream"

            filename = file_path.name

            payload = FileOutputPayload(
                type="file_output",
                filename=filename,
                content_type=content_type,
                path=path,
            )
            self._publish(AgentEvent(payload=payload))
            logger.info("Emitted file_output event for %s (%s, %d bytes)", filename, content_type, file_size)

            return {
                "status": "ok",
                "message": f"File '{filename}' ({file_size} bytes, {content_type}) sent to the UI.",
            }
        except _NotSendableError as exc:
            return {"status": "error", "message": str(exc)}
        except PermissionError:
            return {"status": "error", "message": f"Permission denied: {path}"}
        except OSError as exc:
            logger.exception("Failed to send file %s", path)
            return {"status": "error", "message": f"Failed to read file: {exc}"}
