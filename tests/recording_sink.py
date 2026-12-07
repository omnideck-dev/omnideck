"""An event sink for tests that keeps every event it receives."""

from __future__ import annotations

from typing import Any

from events import AgentEvent


class RecordingSink:
    """Keeps every event added to it, in order."""

    def __init__(self) -> None:
        self.events: list[AgentEvent] = []

    def add_event(self, event: AgentEvent) -> None:
        self.events.append(event)

    def payloads(self, event_type: str) -> list[Any]:
        return [event.payload for event in self.events if event.payload.type == event_type]
