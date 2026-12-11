"""A real vision model over a scripted provider, for the tools that ask it about images."""

from __future__ import annotations

from pathlib import Path

from llm import ChatMessage, ChatResponse
from providers import VisionModel
from settings import SettingsFile


class VisionProvider:
    """Answers each vision request with ``answer``, or raises it, and records what was asked."""

    def __init__(self, answer: str | Exception = "Mock answer") -> None:
        self.answer = answer
        self.prompts: list[str] = []
        self.images: list[str] = []

    async def chat(self, *, model, messages, options=None, think=False):
        self.prompts.append(messages[-1]["content"])
        self.images.extend(image["data"] for image in messages[-1]["images"])
        if isinstance(self.answer, Exception):
            raise self.answer
        return ChatResponse(message=ChatMessage(content=self.answer))


def vision_model(home: Path, provider: VisionProvider) -> VisionModel:
    """A vision model configured to ask ``provider``."""
    settings = SettingsFile(home)
    settings.save({"vision_provider": "vision", "vision_model": "vision-model"})
    return VisionModel(settings, lambda _name: provider)
