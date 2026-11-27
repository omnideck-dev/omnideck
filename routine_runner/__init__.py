"""Routine runner: starts agent runs for routine steps.

Routine storage and scheduling sit below the agent runtime. This package sits
above it, so it is the only routine code allowed to start agents.
"""

from routine_runner._executor import TaskExecutor

__all__ = ["TaskExecutor"]
