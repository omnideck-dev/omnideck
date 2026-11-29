"""The agent loop: one agent's model calls, tool calls, hooks, and context management."""

from ._agent import Agent
from ._agent_capabilities import AgentCapabilities
from ._context import ContextManager, ContextStats, ContextStrategy, History, TriggerPoint
from ._hooks import Hook
from ._span import agent_span
from ._turn import AgentExecutor, ExecutionContext, ExecutionResult, ToolLoopError, get_execution_context

__all__ = [
    "Agent",
    "AgentCapabilities",
    "AgentExecutor",
    "ContextManager",
    "ContextStats",
    "ContextStrategy",
    "ExecutionContext",
    "ExecutionResult",
    "History",
    "Hook",
    "ToolLoopError",
    "TriggerPoint",
    "agent_span",
    "get_execution_context",
]
