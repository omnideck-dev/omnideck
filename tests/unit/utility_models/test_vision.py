"""The vision model asks the provider and model named in settings."""

import pytest

from providers import ChatMessage, ChatResponse
from utility_models import VisionAnswer, VisionModel
from settings import SettingsFile

pytestmark = pytest.mark.unit


class ModelClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def list_models(self):
        return []

    async def chat(self, **request):
        self.calls.append(request)
        return ChatResponse(message=ChatMessage(content="a cat"))


async def test_vision_asks_the_configured_provider_and_model(tmp_path):
    settings = SettingsFile(tmp_path)
    settings.save({
        "vision_provider": "ollama", "vision_model": "llava", "vision_options": {"temperature": 0}, "vision_think": True,
    })
    provider = ModelClient()
    asked: list[str] = []
    vision = VisionModel(settings, lambda name: asked.append(name) or provider)

    answer = await vision.generate("What is it?", "aW1n", media_type="image/jpeg")

    assert answer == VisionAnswer("a cat", "llava")
    assert asked == ["ollama"]
    (call,) = provider.calls
    assert call["model"] == "llava"
    assert call["options"] == {"temperature": 0, "num_predict": 2048}
    assert call["think"] is True
    assert call["messages"] == [{
        "role": "user", "content": "What is it?", "images": [{"data": "aW1n", "media_type": "image/jpeg"}],
    }]


async def test_vision_without_a_configured_model_says_so(tmp_path):
    vision = VisionModel(SettingsFile(tmp_path), lambda _name: ModelClient())
    with pytest.raises(ValueError, match="No vision model configured"):
        await vision.generate("What is it?", "aW1n")
