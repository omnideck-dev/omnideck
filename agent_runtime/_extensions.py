"""A feature's part in every root run, without the runtime knowing the feature."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from agent_core import ExecutionResult
from events import AgentEvent

from ._models import AgentRunRequest, RunAdditions


class RunView(Protocol):
    """What an extension may read about the run it is part of."""

    @property
    def run_id(self) -> str: ...

    @property
    def conversation_id(self) -> str: ...

    def check_stop(self) -> None:
        """Raise ``StopRequestedError`` once the run has been asked to stop."""
        ...

    def chat_events(self) -> list[dict[str, Any]]:
        """The chat's saved events as the root agent sees them, read at the time of the call."""
        ...


class RunExtension(Protocol):
    """A feature's part in every root run. Sub-agents never see extensions.

    ``before_run`` runs inside the run, before the root agent starts. It may
    stop the run by raising ``StopRequestedError``. ``after_run`` runs once
    for every extension whose ``before_run`` returned, after the root agent
    finished. The events it returns are published inside the run, before its
    end marker. ``shutting_down`` is true when the runtime closed and stopped
    the run.
    """

    async def before_run(self, request: AgentRunRequest, run: RunView) -> RunAdditions | None: ...

    def after_run(
        self, request: AgentRunRequest, run: RunView, result: ExecutionResult, *, shutting_down: bool,
    ) -> Sequence[AgentEvent]: ...


__all__ = ["RunExtension", "RunView"]
