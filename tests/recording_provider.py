"""The fake provider, plus a record of what each model call received."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from agent_core import get_execution_context
from providers import FakeProvider


@dataclass
class ModelCall:
    is_root: bool
    tools: dict[str, Callable[..., Any]]


class RecordingProvider(FakeProvider):
    """Answers like the fake provider and keeps each call's agent and tools."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[ModelCall] = []

    def tools(self, *, root: bool = True) -> set[str]:
        """The tool names the first root or sub agent call received."""
        return set(next(call for call in self.calls if call.is_root == root).tools)

    async def chat_stream(self, **kwargs: Any):
        context = get_execution_context()
        self.calls.append(ModelCall(
            is_root=context is None or context.parent is None,
            tools={tool.__name__: tool for tool in kwargs.get("tools") or []},
        ))
        async for chunk in super().chat_stream(**kwargs):
            yield chunk
