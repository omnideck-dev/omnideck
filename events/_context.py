"""Context-bound event publishing and the current chat and agent slots.

A contextvars.ContextVar holds the event sink bound for the current coroutine
context; publish_event writes each event into it. Other slots hold the current
chat id and the stack of agents running in this context. The agent runtime and
the agent loop fill these slots. Everything else only reads them.

Guidelines:
- The bound target is an EventSink — structurally, anything with add_event.
  It records the event synchronously and fans out to its own observers.
- Safe no-op when nothing is bound (tests, or code not running under a turn).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextvars import ContextVar, Token
from typing import Protocol

from ._models import AgentEvent

logger = logging.getLogger(__name__)

AgentFrame = tuple[str, str | None]


class EventSink(Protocol):
    """The write side of a conversation's event log.

    publish_event needs exactly one capability from whatever it is bound to:
    append an event, which the implementor records and fans out to its own
    observers. Declaring the dependency structurally lets the events layer stay
    unaware of the concrete conversation type, which avoids an import cycle.
    """

    def add_event(self, event: AgentEvent) -> None: ...

    def subscribe(self, handler: Callable[[AgentEvent], object]) -> None: ...

    def unsubscribe(self, handler: Callable[[AgentEvent], object]) -> None: ...


_current_conversation: ContextVar[EventSink | None] = ContextVar("assistant_events_current_conversation", default=None)

_context_stack: ContextVar[tuple[AgentFrame, ...]] = ContextVar("assistant_events_context_stack", default=())

_conversation_id: ContextVar[str | None] = ContextVar("turn_conversation_id", default=None)


def get_current_conversation() -> EventSink | None:
    """Return the event sink bound for this context, or None."""
    return _current_conversation.get()


def set_current_conversation(conv: EventSink | None) -> Token[EventSink | None]:
    """Bind an event sink as the active write target. Returns the reset token."""
    return _current_conversation.set(conv)


def reset_current_conversation(token: Token[EventSink | None]) -> None:
    """Restore the previous binding."""
    _current_conversation.reset(token)


def get_conversation_id() -> str | None:
    """Return the id of the chat the current context runs in, or None."""
    return _conversation_id.get()


def set_conversation_id(conversation_id: str | None) -> Token[str | None]:
    """Bind the current chat id. Returns the reset token."""
    return _conversation_id.set(conversation_id)


def reset_conversation_id(token: Token[str | None]) -> None:
    """Restore the chat id bound before ``set_conversation_id``."""
    _conversation_id.reset(token)


def get_agent_stack() -> tuple[AgentFrame, ...]:
    """Return the (agent id, agent name) frames of the agents running here, outermost first."""
    return _context_stack.get()


def set_agent_stack(frames: tuple[AgentFrame, ...]) -> Token[tuple[AgentFrame, ...]]:
    """Bind the agent frames for this context. Returns the reset token."""
    return _context_stack.set(frames)


def reset_agent_stack(token: Token[tuple[AgentFrame, ...]]) -> None:
    """Restore the agent frames bound before ``set_agent_stack``."""
    _context_stack.reset(token)


def get_current_agent_name() -> str | None:
    """Return the agent name from the top of the context stack, or None."""
    stack = _context_stack.get()
    return stack[-1][1] if stack else None


def get_current_agent_id() -> str | None:
    """Return the context id from the top of the context stack, or None."""
    stack = _context_stack.get()
    return stack[-1][0] if stack else None


def get_current_depth() -> int:
    """Return the current nesting depth (0 = root, 1+ = sub-agents)."""
    stack = _context_stack.get()
    return max(0, len(stack) - 1) if stack else 0


def publish_event(event: AgentEvent) -> None:
    """Publish an AgentEvent to the active conversation.

    Enriches the event with the current agent name / depth / agent id
    from the context stack, then writes it to the conversation. The
    conversation appends synchronously and fans out to its observers
    (disk writer, SSE stream, etc.). No-op when no conversation is bound.

    Args:
        event: The AgentEvent instance to publish.
    """
    conv = _current_conversation.get()
    if conv is None:
        logger.debug("No active conversation; dropping event.")
        return

    stack = _context_stack.get()
    enriched = event.model_copy(
        update={
            "agent_name": stack[-1][1] if stack else None,
            "depth": len(stack) - 1 if stack else 0,
            "agent_id": stack[-1][0] if stack else None,
        }
    )
    try:
        conv.add_event(enriched)
    except Exception:  # pragma: no cover - defensive
        logger.exception("Failed to add event to conversation")
