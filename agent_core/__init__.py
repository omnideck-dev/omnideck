"""The agent loop: one agent's model calls, tool calls, hooks, and context management."""

from ._agent import Agent
from ._agent_capabilities import AgentCapabilities, get_active_agent_capabilities
from ._context import ContextManager, ContextStats, ContextStrategy, History, TriggerPoint, estimate_tokens
from ._hooks import (
    BudgetGuard,
    ContextHook,
    LoggingHook,
    LoadedSkillHook,
    LoopDetector,
    NudgeHook,
    StopHook,
    Hook,
    ToolResultCapHook,
    default_hooks,
)
from ._span import agent_span
from ._turn import AgentExecutor, ExecutionContext, ExecutionResult, ToolLoopError, get_execution_context

__all__ = [
    "Agent",
    "AgentCapabilities",
    "AgentExecutor",
    "BudgetGuard",
    "ContextHook",
    "ContextManager",
    "ContextStats",
    "ContextStrategy",
    "ExecutionContext",
    "ExecutionResult",
    "History",
    "Hook",
    "LoadedSkillHook",
    "LoggingHook",
    "LoopDetector",
    "NudgeHook",
    "StopHook",
    "ToolLoopError",
    "ToolResultCapHook",
    "TriggerPoint",
    "agent_span",
    "default_hooks",
    "estimate_tokens",
    "get_active_agent_capabilities",
    "get_execution_context",
]
