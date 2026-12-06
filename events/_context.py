"""The event sink protocol and the rule that credits each event to its agent."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

from ._models import AgentEvent

logger = logging.getLogger(__name__)

AgentFrame = tuple[str, str | None]

Publish = Callable[[AgentEvent], None]


class EventSink(Protocol):
    """The write side of a conversation's event log.

    The implementor records each event and fans it out to its own observers.
    Declaring the dependency structurally lets the events layer stay unaware
    of the concrete conversation type, which avoids an import cycle.
    """

    def add_event(self, event: AgentEvent) -> None: ...


def publish_to(sink: EventSink, frames: tuple[AgentFrame, ...], event: AgentEvent) -> None:
    """Attribute the event to the innermost agent in frames and add it to the sink.

    A failing sink is logged and never raised to the publisher.
    """
    enriched = event.model_copy(
        update={
            "agent_name": frames[-1][1] if frames else None,
            "depth": len(frames) - 1 if frames else 0,
            "agent_id": frames[-1][0] if frames else None,
        }
    )
    try:
        sink.add_event(enriched)
    except Exception:  # pragma: no cover - defensive
        logger.exception("Failed to add event to conversation")
