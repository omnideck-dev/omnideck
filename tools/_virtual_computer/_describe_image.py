"""Tool for analyzing images using the vision model."""

from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
from pathlib import Path

from utility_models import VisionModel

logger = logging.getLogger(__name__)

_SUPPORTED_IMAGE_TYPES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "image/bmp",
        "image/tiff",
    }
)


class DescribeImageTool:
    """The tool that asks the vision model about an image file."""

    _vision: VisionModel

    async def describe_image(
        self,
        path: str,
        prompt: str = "Describe this image concisely. List key visual elements and any readable text.",
    ) -> str:
        """Analyze an image file using the vision model.

        Args:
            path: Absolute path to the image file
            prompt: Question or instruction about the image.

        Returns:
            The vision model's textual response.
        """
        t0 = asyncio.get_event_loop().time()

        file_path = Path(path)

        content_type, _ = mimetypes.guess_type(file_path.name)
        if content_type not in _SUPPORTED_IMAGE_TYPES:
            return "Error: Unsupported image type '{}' for {}. Supported: {}".format(
                content_type,
                file_path.name,
                ", ".join(sorted(_SUPPORTED_IMAGE_TYPES)),
            )

        try:
            raw = await asyncio.to_thread(file_path.read_bytes)
        except FileNotFoundError:
            return f"Error: File not found: {path}"
        except IsADirectoryError:
            return f"Error: Path is not a file: {path}"
        except PermissionError:
            return f"Error: Permission denied: {path}"
        except OSError as exc:
            logger.exception("Failed to read image file %s", path)
            return f"Error: Failed to read file: {exc}"

        encoded = base64.b64encode(raw).decode("ascii")

        from providers import ProviderError

        try:
            vision = await self._vision.generate(prompt, encoded, media_type=content_type or "image/png")
        except ValueError as exc:
            return f"Error: {exc}"
        except ProviderError as exc:
            logger.exception("Vision model failed for image %s", path)
            return f"Error: Vision model failed: {exc}"

        answer = vision.text
        if not answer:
            return "Error: Vision model did not return a response."

        from tools._vision_logging import log_vision_panel

        elapsed_ms = (asyncio.get_event_loop().time() - t0) * 1000
        log_vision_panel(
            "describe_image",
            vision.model,
            prompt,
            answer,
            elapsed_ms,
            image_source=path,
        )

        return answer
