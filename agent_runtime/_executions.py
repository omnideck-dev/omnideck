"""The agents running inside one run."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from agent_core import ExecutionContext, get_execution_context
from conversations import ConversationHistory
from events import ExecutionControl

from ._run_events import ChildEvents, RunEvents


class RunExecutions:
    """Create, track and finish the root agent and every sub agent of one run."""

    def __init__(self, root: ExecutionContext, events: RunEvents, stop_event: asyncio.Event) -> None:
        self._events = events
        self._stop_event = stop_event
        self.root = root
        self.running: dict[str, ExecutionContext] = {root.execution_id: root}

    def require_parent(self, parent: ExecutionContext) -> None:
        if self.running.get(parent.execution_id) is not parent or get_execution_context() is not parent:
            raise RuntimeError("Spawn tool is only valid inside its owning parent execution")

    def create_child(self, parent: ExecutionContext, agent_name: str) -> tuple[ExecutionContext, ConversationHistory]:
        """Register a sub agent and return it with the history that receives only its events."""
        self.require_parent(parent)
        parent.control.check_stop()
        execution_id = f"{parent.execution_id}.agent.{uuid4().hex}"
        history = ConversationHistory(conversation_id=parent.conversation_id, agent_id=execution_id)
        child = ExecutionContext(
            execution_id=execution_id,
            agent_name=agent_name,
            conversation_id=parent.conversation_id,
            event_sink=ChildEvents(self._events, history),
            control=ExecutionControl(self._stop_event),
            parent=parent,
        )
        self.running[execution_id] = child
        return child, history

    def finish(self, execution: ExecutionContext) -> None:
        self.running.pop(execution.execution_id, None)

    def close(self) -> None:
        """End every execution."""
        self.running.clear()


__all__ = ["RunExecutions"]
