"""Describe images with the vision utility model."""

from collections.abc import Callable
from typing import Any, NamedTuple

from providers import ProviderClient
from settings import SettingsReader

from ._calls import prepare_utility_call


class VisionAnswer(NamedTuple):
    """The vision model's reply and the model that wrote it."""

    text: str
    model: str


class VisionModel:
    """Sends image prompts to the vision model named in the user's settings.

    Args:
        settings: The user's settings, which name the vision provider, model,
            options and thinking flag.
        get_client: Returns the client for a connected provider by name.
    """

    def __init__(self, settings: SettingsReader, get_client: Callable[[str], ProviderClient]) -> None:
        self._settings = settings
        self._get_client = get_client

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
        call = await prepare_utility_call("vision", self._settings, self._get_client)
        if call is None:
            msg = "No vision model configured. Set one in Settings > System."
            raise ValueError(msg)

        messages: list[dict[str, Any]] = [{
            "role": "user",
            "content": prompt,
            "images": [{"data": image_base64, "media_type": media_type}],
        }]
        response = await call.client.chat(
            model=call.model,
            messages=messages,
            options=call.options,
            think=call.think,
            model_info=call.model_info,
        )
        return VisionAnswer(response.message.content or "", call.model)
