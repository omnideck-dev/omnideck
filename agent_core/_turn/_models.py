"""Explicit inputs and completion values for one agent core execution."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Literal

from agent_core._agent_capabilities import AgentCapabilities, _active_agent_capabilities
from events import (
    AgentFrame,
    EventSink,
    ExecutionControl,
    StopRequestedError,
    reset_agent_stack,
    reset_conversation_id,
    reset_current_conversation,
    reset_execution_control,
    set_agent_stack,
    set_conversation_id,
    set_current_conversation,
    set_execution_control,
)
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
    conversation_id: str
    run_id: str
    event_sink: EventSink
    control: ExecutionControl
    parent_execution_id: str | None = None
    ancestors: tuple[AgentFrame, ...] = ()

    @contextmanager
    def bind(self, name: str, capabilities: AgentCapabilities) -> Iterator[None]:
        conversation_token = set_conversation_id(self.conversation_id)
        sink_token = set_current_conversation(self.event_sink)
        stack_token = set_agent_stack((*self.ancestors, (self.execution_id, name)))
        capabilities_token = _active_agent_capabilities.set(capabilities)
        control_token = set_execution_control(self.control)
        execution_token = _current_execution.set(self)
        try:
            yield
        finally:
            _current_execution.reset(execution_token)
            reset_execution_control(control_token)
            _active_agent_capabilities.reset(capabilities_token)
            reset_agent_stack(stack_token)
            reset_current_conversation(sink_token)
            reset_conversation_id(conversation_token)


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
