from __future__ import annotations

import asyncio
from typing import Any

from tests.fake_api import FakeApi


class HeldChats(FakeApi):
    def __init__(self) -> None:
        super().__init__()
        self._released: dict[str, asyncio.Event] = {}
        self._waiting: dict[str, asyncio.Event] = {}
        self._open = asyncio.Event()
        self.requests: list[list[dict[str, Any]]] = []

    def release(self, message: str) -> None:
        self._released.setdefault(message, asyncio.Event()).set()

    def release_all(self) -> None:
        self._open.set()
        for released in self._released.values():
            released.set()

    async def waiting(self, message: str) -> None:
        async with asyncio.timeout(5):
            await self._waiting.setdefault(message, asyncio.Event()).wait()

    async def chat_stream(self, **kwargs: Any):
        messages = kwargs["messages"]
        self.requests.append(list(messages))
        asked = next(message["content"] for message in reversed(messages) if message["role"] == "user")
        self._waiting.setdefault(asked, asyncio.Event()).set()
        if not self._open.is_set():
            await self._released.setdefault(asked, asyncio.Event()).wait()
        async for chunk in super().chat_stream(**kwargs):
            yield chunk
