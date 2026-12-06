"""Publishing and chat lookup for whichever agent execution is running."""

from __future__ import annotations

import logging

from agent_core import get_execution_context
from events import AgentEvent

logger = logging.getLogger(__name__)


def publish_current(event: AgentEvent) -> None:
    """Publish the event through the running execution, or drop it when none is running."""
    context = get_execution_context()
    if context is None:
        logger.debug("No running execution; dropping %s event.", event.payload.type)
        return
    context.publish(event)


def current_conversation_id() -> str | None:
    """Return the chat id of the running execution, or None when none is running."""
    context = get_execution_context()
    return context.conversation_id if context is not None else None
