"""Conversation history derived from an append-only event log.

The history surface other code sees — ``messages``,
``non_system_messages`` — is computed on demand from two pieces of
state:

- ``_system_message``: the system prompt currently active for this
  agent. Held outside the event log because the system prompt is
  refreshed every turn from agent + skill state rather than being a
  recorded interaction.
- ``_events``: the in-memory copy of the persisted events.jsonl log.
  Populated at construction by ``seed_events`` and kept in sync with
  live events by ``add_event``.

``non_system_messages`` runs ``build_llm_view`` against ``_events`` to
produce the LLM-shaped message list for this agent.
"""

import logging
from collections.abc import Callable
from contextlib import suppress
from typing import Any

from events import AgentEvent

from ._llm_view import build_llm_view, events_for_agent

logger = logging.getLogger(__name__)

_RETAINED_EVENT_TYPES: frozenset[str] = frozenset({
    "user_message",
    "iteration",
    "tool_result",
    "compaction",
    "agent_started",
    "agent_completed",
    "file_output",
    "spawn_requested",
})


class ConversationHistory:
    """LLM message history as a view over an event log."""

    def __init__(
        self,
        *,
        conversation_id: str,
        agent_id: str | None = None,
    ) -> None:
        # The system message is the one part of the LLM view that isn't an
        # event; everything else is reconstructed from the event log.
        self._system_message: dict[str, Any] | None = None
        self._conversation_id = conversation_id
        # None = root view (depth-0 agents only). Set explicitly for sub-agents.
        self._agent_id = agent_id
        self._events: list[dict[str, Any]] = []
        # Observers fan-out: disk writer, SSE stream, future webhooks, etc.
        # The conversation IS the canonical state, not a subscriber, so the
        # observer list never includes the conversation's own append.
        self._observers: list[Callable[[AgentEvent], object]] = []

    # -- read-only access --------------------------------------------------

    @property
    def messages(self) -> list[dict[str, Any]]:
        """LLM-ready messages derived from the append-only conversation."""
        body = self.non_system_messages
        if self._system_message is None:
            return body
        return [dict(self._system_message), *body]

    @property
    def non_system_messages(self) -> list[dict[str, Any]]:
        """The LLM message list derived from the recorded events, without the system message."""
        return build_llm_view(self._events, agent_filter=self._agent_id)

    @property
    def scoped_events(self) -> list[dict[str, Any]]:
        """The events that make up *this* history's thread.

        Same membership the derived message view uses (root view for the
        root history, exact agent_id for a sub-agent). Used by compaction
        to resolve kept bounds so it counts the right iterations.
        """
        return events_for_agent(self._events, self._agent_id)

    # -- mutation ----------------------------------------------------------

    def set_system_message(self, content: str) -> None:
        """Replace or set the system message."""
        self._system_message = {"role": "system", "content": content}

    def seed_events(self, events: list[dict[str, Any]]) -> None:
        """Replace the in-memory event log with *events*.

        Used at construction / resume time to populate from disk before
        live events start arriving via ``add_event``.
        """
        self._events = list(events)

    def add_event(self, event: AgentEvent) -> None:
        """Canonical write: append + fan out to observers.

        Synchronously updates the in-memory event log for retained event
        types (so the next read of ``messages`` reflects this event), then
        notifies every observer. Observers receive every event regardless of
        type; persistence and the UI stream also handle types the in-memory
        log doesn't retain.
        """
        if event.payload.type in _RETAINED_EVENT_TYPES or event.model_text:
            self._events.append(event.to_flat_dict(self._conversation_id))
        for obs in tuple(self._observers):
            try:
                obs(event)
            except Exception:  # pragma: no cover - defensive
                logger.exception("Conversation observer failed")

    def subscribe(self, handler: Callable[[AgentEvent], object]) -> None:
        """Attach an observer that receives every event added to this conversation.

        Idempotent — subscribing the same handler twice is a no-op.
        """
        if handler not in self._observers:
            self._observers.append(handler)

    def unsubscribe(self, handler: Callable[[AgentEvent], object]) -> None:
        """Detach a previously-subscribed observer. Idempotent."""
        with suppress(ValueError):
            self._observers.remove(handler)
