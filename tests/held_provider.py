"""The fake provider, holding each chat's model call until the test releases that chat."""

from __future__ import annotations

import asyncio
from typing import Any

from agent_core import get_execution_context
from providers import FakeProvider


class HeldProvider(FakeProvider):
    """Answers like the fake provider, but holds each chat's model call until the test releases that chat.

    A stopped run is let through at once, so the run ends the way a stop ends a real model stream.
    """

    def __init__(self) -> None:
        super().__init__()
        self._released: dict[str, asyncio.Event] = {}
        self._waiting: dict[str, asyncio.Event] = {}
        self.requests: list[list[dict[str, Any]]] = []

    def _event(self, events: dict[str, asyncio.Event], conversation_id: str) -> asyncio.Event:
        return events.setdefault(conversation_id, asyncio.Event())

    def release(self, conversation_id: str) -> None:
        self._event(self._released, conversation_id).set()

    def hold(self, conversation_id: str) -> None:
        """Hold the chat's next model call again."""
        self._released.pop(conversation_id, None)
        self._waiting.pop(conversation_id, None)

    async def waiting(self, conversation_id: str, timeout: float = 5) -> None:
        """Wait until a model call for the chat is being held."""
        async with asyncio.timeout(timeout):
            await self._event(self._waiting, conversation_id).wait()

    async def chat_stream(self, **kwargs: Any):
        context = get_execution_context()
        assert context is not None
        self.requests.append(list(kwargs["messages"]))
        self._event(self._waiting, context.conversation_id).set()
        gates = {
            asyncio.create_task(self._event(self._released, context.conversation_id).wait()),
            asyncio.create_task(context.control.stop_event.wait()),
        }
        try:
            await asyncio.wait(gates, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for gate in gates:
                gate.cancel()
        async for chunk in super().chat_stream(**kwargs):
            yield chunk
