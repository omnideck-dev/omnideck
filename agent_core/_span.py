"""Attribution and lifecycle events for one agent execution."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from events import AgentCompletedPayload, AgentEvent, AgentStartedPayload, StopRequestedError

from ._agent_capabilities import AgentCapabilities
from ._turn import ExecutionContext

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator


@asynccontextmanager
async def agent_span(
    execution: ExecutionContext,
    *,
    agent_capabilities: AgentCapabilities | None = None,
    instruction: str | None = None,
    profile_name: str | None = None,
    correlation_id: str | None = None,
) -> AsyncGenerator[str, None]:
    """Bind a caller-owned execution and publish its started and completed events."""
    capabilities = agent_capabilities if agent_capabilities is not None else AgentCapabilities([])
    with execution.bind(capabilities):
        execution.publish(AgentEvent(payload=AgentStartedPayload(
            type="agent_started", agent_id=execution.execution_id, agent_name=execution.agent_name,
            parent_agent_id=execution.parent_execution_id, instruction=instruction, profile_name=profile_name,
            correlation_id=correlation_id,
        )))
        status = "success"
        try:
            yield execution.execution_id
        except (StopRequestedError, asyncio.CancelledError):
            status = "stopped"
            raise
        except Exception:
            status = "error"
            raise
        finally:
            execution.publish(AgentEvent(payload=AgentCompletedPayload(
                type="agent_completed", agent_id=execution.execution_id, agent_name=execution.agent_name,
                status=status,
            )))
