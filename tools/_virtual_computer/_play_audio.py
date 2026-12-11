"""Tool for playing an audio file directly in the browser."""

from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
from pathlib import Path

from events import AgentEvent, AudioPlaybackPayload, Publish

logger = logging.getLogger(__name__)


class PlayAudioTool:
    """The tool that plays an audio file in the user's browser."""

    _publish: Publish

    async def play_audio(self, path: str) -> dict[str, str]:
        """Play an audio file in the browser.

        Supports WAV, MP3, OGG, FLAC, etc. Generate the audio file first,
        then pass its path here.

        Args:
            path: Absolute path to the audio file.

        Returns:
            Dict with ``status`` and ``message``.
        """
        file_path = Path(path)

        try:
            raw = await asyncio.to_thread(file_path.read_bytes)

            content_type, _ = mimetypes.guess_type(file_path.name)
            if content_type is None or not content_type.startswith("audio/"):
                content_type = "audio/mpeg"

            encoded = base64.b64encode(raw).decode("ascii")

            payload = AudioPlaybackPayload(
                type="audio_playback",
                content_type=content_type,
                content=encoded,
            )
            self._publish(AgentEvent(payload=payload))
            logger.info("Emitted audio_playback event for %s (%s, %d bytes)", file_path.name, content_type, len(raw))

            return {"status": "ok", "message": f"Playing '{file_path.name}' ({len(raw)} bytes)."}
        except FileNotFoundError:
            return {"status": "error", "message": f"File not found: {path}"}
        except IsADirectoryError:
            return {"status": "error", "message": f"Path is not a file: {path}"}
        except PermissionError:
            return {"status": "error", "message": f"Permission denied: {path}"}
        except OSError as exc:
            logger.exception("Failed to read audio file %s", path)
            return {"status": "error", "message": f"Failed to read file: {exc}"}
