"""The configured vision model, reached through the provider it is set up on."""

import logging
from collections.abc import Callable
from typing import Any, NamedTuple

from llm import Provider
from settings import SettingsReader

logger = logging.getLogger(__name__)


class VisionAnswer(NamedTuple):
    """The vision model's reply and the model that wrote it."""

    text: str
    model: str


class VisionModel:
    """Sends image prompts to the vision model named in the user's settings.

    Args:
        settings: The user's settings, which name the vision provider, model,
            options and thinking flag.
        provider_for: Resolves a configured LLM provider by name.
    """

    def __init__(self, settings: SettingsReader, provider_for: Callable[[str], Provider]) -> None:
        self._settings = settings
        self._provider_for = provider_for

    async def generate(self, prompt: str, image_base64: str, *, media_type: str = "image/png") -> VisionAnswer:
        """Send an image and a prompt to the configured vision model.

        Args:
            prompt: Question or instruction about the image.
            image_base64: Base64-encoded image data.
            media_type: MIME type of the image.

        Returns:
            The model's text response and the model's name.

        Raises:
            ValueError: If no vision provider or model is configured.
            ProviderError: If the provider call fails.
        """
        settings = self._settings.load()
        vision_model = settings.get("vision_model")
        vision_provider = settings.get("vision_provider")
        if not vision_model or not vision_provider:
            msg = "No vision model configured. Set one in Settings > System."
            raise ValueError(msg)

        vision_options: dict[str, Any] = dict(settings.get("vision_options") or {})
        vision_think = bool(settings.get("vision_think") or False)
        messages: list[dict[str, Any]] = [{
            "role": "user",
            "content": prompt,
            "images": [{"data": image_base64, "media_type": media_type}],
        }]
        response = await self._provider_for(vision_provider).chat(
            model=vision_model,
            messages=messages,
            options=vision_options,
            think=vision_think,
        )
        return VisionAnswer(response.message.content or "", vision_model)


__all__ = ["VisionAnswer", "VisionModel"]
