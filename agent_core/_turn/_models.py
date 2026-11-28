"""Explicit inputs and completion values for one agent core execution."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Literal

from agent_core._agent_capabilities import AgentCapabilities, _active_agent_capabilities
from events import AgentEvent, AgentFrame, EventSink, ExecutionControl, StopRequestedError, bind_scope, publish_to
from llm import TokenUsage


_current_execution: ContextVar[ExecutionContext | None] = ContextVar("execution_context", default=None)


def get_execution_context() -> ExecutionContext | None:
    """Return the caller-supplied execution context bound to this coroutine."""
    return _current_execution.get()


class ToolLoopError(Exception):
    """An execution failed while processing a model or tool request."""


@dataclass(frozen=True)
class ExecutionContext:
    """Identity, event destination, and controls supplied by the execution owner.

    Binding does not emit lifecycle events or register a run. Those remain the
    caller's responsibility. Tools and hooks see these same explicit inputs
    through scoped convenience accessors.
    """

    execution_id: str
    agent_name: str
    conversation_id: str
    run_id: str
    event_sink: EventSink
    control: ExecutionControl
    parent_execution_id: str | None = None
    ancestors: tuple[AgentFrame, ...] = ()

    @property
    def frames(self) -> tuple[AgentFrame, ...]:
        """The agent frames of this execution, outermost first, ending with this agent."""
        return (*self.ancestors, (self.execution_id, self.agent_name))

    def publish(self, event: AgentEvent) -> None:
        """Send an event to this execution's sink, attributed to this agent."""
        publish_to(self.event_sink, self.frames, event)

    @contextmanager
    def bind(self, capabilities: AgentCapabilities) -> Iterator[None]:
        capabilities_token = _active_agent_capabilities.set(capabilities)
        execution_token = _current_execution.set(self)
        try:
            with bind_scope(self.event_sink, conversation_id=self.conversation_id, frames=self.frames):
                yield
        finally:
            _current_execution.reset(execution_token)
            _active_agent_capabilities.reset(capabilities_token)


@dataclass(frozen=True)
class ExecutionResult:
    """Completion for this execution only; child usage is not counted here."""

    status: Literal["success", "stopped", "error"]
    output: str | None = None
    finish_reason: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    error: str | None = None
    retryable: bool = False

    def raise_for_status(self) -> None:
        """Propagate an unsuccessful outcome when the caller requires success."""
        if self.status == "stopped":
            raise StopRequestedError()
        if self.status == "error":
            raise ToolLoopError(self.error)
