"""React loop: iterative LLM-call → tool-execution cycle and turn lifecycle.

This package provides:
- ``AgentExecutor``: Execution engine driving the chat/tool loop.
- Accessors for the supplied execution context.
"""

from ._execution import AgentExecutor
from ._models import ExecutionContext, ExecutionResult, ToolLoopError, get_execution_context

__all__ = [
    "AgentExecutor",
    "ExecutionContext",
    "ExecutionResult",
    "ToolLoopError",
    "get_execution_context",
]
