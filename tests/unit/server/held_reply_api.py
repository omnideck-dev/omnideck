"""A fake model that records each request and can hold its reply until a test releases it."""

from __future__ import annotations

import asyncio
import copy
from typing import Any

from providers import ChatMessage, ChatResponse

from tests.provider_clients import ListsNoModels


class HeldReplyApi(ListsNoModels):
    """Answers every request with one short reply. A held provider waits for ``release`` before replying."""

    def __init__(self, reply: str = "Done.", *, held: bool = False) -> None:
        self.reply = reply
        self.requests: list[dict[str, Any]] = []
        self.received = asyncio.Event()
        self.release = asyncio.Event()
        if not held:
            self.release.set()

    def hold(self) -> None:
        """Hold the replies to the requests that arrive from now on."""
        self.received.clear()
        self.release.clear()

    async def chat(
        self, *, model: str, messages: list[dict[str, Any]], tools: list | None = None,
        options: dict[str, Any] | None = None, think: bool = False, model_info: Any = None,
    ) -> ChatResponse:
        self.requests.append({"model": model, "messages": copy.deepcopy(messages)})
        self.received.set()
        await self.release.wait()
        return ChatResponse(message=ChatMessage(content=self.reply), done_reason="stop")

    async def chat_stream(self, **kwargs: Any):
        yield await self.chat(**kwargs)

    def user_messages(self) -> list[str]:
        """The text of every user message the model was sent, across all requests, without repeats."""
        seen: list[str] = []
        for request in self.requests:
            for message in request["messages"]:
                if message.get("role") == "user" and message.get("content") not in seen:
                    seen.append(message.get("content"))
        return seen
