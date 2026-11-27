"""Attribution and lifecycle events for one agent execution."""

from __future__ import annotations

import asyncio
import itertools
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Protocol

from events import (
    AgentCompletedPayload,
    AgentEvent,
    AgentStartedPayload,
    ExecutionControl,
    StopRequestedError,
    get_agent_stack,
    get_execution_control,
    publish_event,
    reset_agent_stack,
    reset_execution_control,
    set_agent_stack,
    set_execution_control,
)

from ._agent_capabilities import AgentCapabilities, _active_agent_capabilities

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from contextlib import AbstractContextManager

class ExecutionScope(Protocol):
    """The identity and binding an owner supplies for one agent execution."""

    @property
    def execution_id(self) -> str: ...

    @property
    def parent_execution_id(self) -> str | None: ...

    def bind(self, name: str, capabilities: AgentCapabilities) -> AbstractContextManager[None]: ...


_subcontext_counter = itertools.count(1)
_ROOT_CONTEXT_ID = "root"


def _make_child_context_id(label: str | None = None) -> str:
    """Create a child context id derived from the current stack top."""
    stack = get_agent_stack()
    parent_id = stack[-1][0] if stack else _ROOT_CONTEXT_ID
    raw = (label or "child").lower()
    safe = "".join(c if c.isalnum() else "_" for c in raw).strip("_") or "child"
    return f"{parent_id}.{safe}.{next(_subcontext_counter)}"


@asynccontextmanager
async def agent_span(
    agent_name: str | None = None,
    instruction: str | None = None,
    agent_capabilities: AgentCapabilities | None = None,
    profile_name: str | None = None,
    correlation_id: str | None = None,
    *,
    execution: ExecutionScope | None = None,
) -> AsyncGenerator[str, None]:
    """Bind attribution and emit lifecycle for a caller-owned execution.

    Standalone agent core callers can omit execution to create a local scope. Runtime
    callers supply identity, control, and sink explicitly; no run registry or
    process-global nudge queue is created here.
    """
    capabilities = agent_capabilities if agent_capabilities is not None else AgentCapabilities([])
    if execution is not None:
        with execution.bind(agent_name or "", capabilities):
            async with _agent_lifecycle(
                execution.execution_id, execution.parent_execution_id, agent_name,
                instruction, profile_name, correlation_id,
            ):
                yield execution.execution_id
        return

    stack = get_agent_stack()
    context_id = _make_child_context_id(agent_name)
    parent_id = stack[-1][0] if stack else None
    stack_token = set_agent_stack((*stack, (context_id, agent_name)))
    capabilities_token = _active_agent_capabilities.set(capabilities)
    parent_control = get_execution_control()
    control = ExecutionControl()
    if parent_control is not None:
        control.stop_event = parent_control.stop_event
    control_token = set_execution_control(control)
    try:
        async with _agent_lifecycle(context_id, parent_id, agent_name, instruction, profile_name, correlation_id):
            yield context_id
    finally:
        reset_execution_control(control_token)
        _active_agent_capabilities.reset(capabilities_token)
        reset_agent_stack(stack_token)


@asynccontextmanager
async def _agent_lifecycle(
    context_id: str,
    parent_id: str | None,
    agent_name: str | None,
    instruction: str | None,
    profile_name: str | None,
    correlation_id: str | None,
) -> AsyncGenerator[None, None]:
    publish_event(AgentEvent(payload=AgentStartedPayload(
        type="agent_started", agent_id=context_id, agent_name=agent_name or "",
        parent_agent_id=parent_id, instruction=instruction, profile_name=profile_name,
        correlation_id=correlation_id,
    )))
    status = "success"
    try:
        yield
    except (StopRequestedError, asyncio.CancelledError):
        status = "stopped"
        raise
    except Exception:
        status = "error"
        raise
    finally:
        publish_event(AgentEvent(payload=AgentCompletedPayload(
            type="agent_completed", agent_id=context_id, agent_name=agent_name or "", status=status,
        )))
