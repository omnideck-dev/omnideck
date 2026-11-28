"""Context-bound event publishing and the current chat and agent slots.

A contextvars.ContextVar holds the event sink bound for the current coroutine
context; publish_event writes each event into it. Other slots hold the current
chat id and the stack of agents running in this context. The agent runtime and
the agent loop fill these slots. Everything else only reads them.

Guidelines:
- The bound target is an EventSink, structurally anything with add_event.
- Safe no-op when nothing is bound (tests, or code not running under a turn).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Protocol

from ._models import AgentEvent

logger = logging.getLogger(__name__)

AgentFrame = tuple[str, str | None]


class EventSink(Protocol):
    """The write side of a conversation's event log.

    The implementor records each event and fans it out to its own observers.
    Declaring the dependency structurally lets the events layer stay unaware
    of the concrete conversation type, which avoids an import cycle.
    """

    def add_event(self, event: AgentEvent) -> None: ...


_current_sink: ContextVar[EventSink | None] = ContextVar("assistant_events_current_conversation", default=None)

_context_stack: ContextVar[tuple[AgentFrame, ...]] = ContextVar("assistant_events_context_stack", default=())

_conversation_id: ContextVar[str | None] = ContextVar("turn_conversation_id", default=None)


@contextmanager
def bind_scope(
    sink: EventSink,
    *,
    conversation_id: str | None,
    frames: tuple[AgentFrame, ...],
) -> Iterator[None]:
    """Bind the event sink, chat id and agent frames for code running in this scope."""
    conversation_token = _conversation_id.set(conversation_id)
    sink_token = _current_sink.set(sink)
    stack_token = _context_stack.set(frames)
    try:
        yield
    finally:
        _context_stack.reset(stack_token)
        _current_sink.reset(sink_token)
        _conversation_id.reset(conversation_token)


def get_conversation_id() -> str | None:
    """Return the id of the chat the current context runs in, or None."""
    return _conversation_id.get()


def get_current_agent_id() -> str | None:
    """Return the context id from the top of the context stack, or None."""
    stack = _context_stack.get()
    return stack[-1][0] if stack else None


def get_current_depth() -> int:
    """Return the current nesting depth (0 = root, 1+ = sub-agents)."""
    stack = _context_stack.get()
    return max(0, len(stack) - 1) if stack else 0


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


def publish_event(event: AgentEvent) -> None:
    """Publish an AgentEvent to the sink bound for this scope, attributed to the current agent.

    No-op when no sink is bound.
    """
    sink = _current_sink.get()
    if sink is None:
        logger.debug("No active conversation; dropping event.")
        return
    publish_to(sink, _context_stack.get(), event)
