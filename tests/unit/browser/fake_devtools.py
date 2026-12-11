"""A DevTools session fake that answers main-world evaluation for test frames."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

FrameEvaluator = Callable[[Any, str], Awaitable[Any]]


async def evaluate_with_frame(frame: Any, expression: str) -> Any:
    """Answer an evaluation with the frame's own ``evaluate`` method."""
    return await frame.evaluate(expression)


class FakeDevToolsSession:
    """Answer the protocol calls native evaluation makes for one frame."""

    def __init__(self, frame: Any, evaluate: FrameEvaluator) -> None:
        self.frame = frame
        self.evaluate = evaluate
        self.listeners: dict[str, list[Callable[[dict[str, Any]], None]]] = {}
        self.expressions: list[str] = []
        self.detached = False

    def on(self, event: str, handler: Callable[[dict[str, Any]], None]) -> None:
        self.listeners.setdefault(event, []).append(handler)

    def remove_listener(self, event: str, handler: Callable[[dict[str, Any]], None]) -> None:
        self.listeners.get(event, []).remove(handler)

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if method == "Runtime.enable":
            for handler in list(self.listeners.get("Runtime.executionContextCreated", [])):
                handler({"context": {"id": 1, "uniqueId": "main", "auxData": {"isDefault": True, "frameId": "frame"}}})
            return {}
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "frame"}}}
        if method == "Runtime.evaluate":
            expression = (params or {})["expression"]
            self.expressions.append(expression)
            value = await self.evaluate(self.frame, expression)
            return {"result": {"type": "object", "value": value}}
        return {}

    async def detach(self) -> None:
        self.detached = True


class FakeDevToolsContext:
    """Open fake DevTools sessions and remember each one."""

    def __init__(self, evaluate: FrameEvaluator = evaluate_with_frame) -> None:
        self.evaluate = evaluate
        self.sessions: list[FakeDevToolsSession] = []

    async def new_cdp_session(self, target: Any) -> FakeDevToolsSession:
        session = FakeDevToolsSession(target, self.evaluate)
        self.sessions.append(session)
        return session

    @property
    def evaluated_frames(self) -> list[Any]:
        return [session.frame for session in self.sessions if session.expressions]
