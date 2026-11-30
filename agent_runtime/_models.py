"""Value objects shared by agent runners, sessions, and adapters."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from agent_core import ExecutionResult
from llm import TokenUsage
from events import FileOutputPayload

from events import AgentEvent, GoalQuestionContext
from tool_schemas import Skill


@dataclass(frozen=True, slots=True)
class RunAttachment:
    """One file attached to an agent run."""

    base64_encoded: str
    content_type: str
    filename: str | None = None


@dataclass(frozen=True, slots=True)
class RunPolicy:
    """Explicit history, prompt, and resource lifetime choices for a root run."""

    restore_skills: bool = True
    persist_skills: bool = True
    include_memory: bool = True
    conversation_lifetime: Literal["cached", "run"] = "cached"
    agent_name: str | None = None


@dataclass(frozen=True, slots=True)
class AgentRunRequest:
    """Channel-neutral application input for work that currently becomes a turn.

    Channel adapters translate their native request into this type; the runner
    translates it into the agent core's conversation and turn primitives.

    Attributes:
        trigger: Why a channel started this run without a typed message. The
            runtime passes it through unread; run extensions recognise their own.
        model_text: What the model reads in place of the message, when set.
    """

    conversation_id: str
    message: str
    attachments: Sequence[RunAttachment] | None
    profile_id: str | None
    policy: RunPolicy = RunPolicy()
    trigger: object | None = None
    context: tuple[GoalQuestionContext, ...] = ()
    model_text: str | None = None


@dataclass(frozen=True, slots=True)
class QueuedMessage:
    """A message queued for the agent's next step in an active run."""

    nudge_id: str
    run_id: str


@dataclass(frozen=True, slots=True)
class SequencedEvent:
    """One agent event plus its ordered replay cursor within a run."""

    run_id: str
    seq: int
    event: AgentEvent


@dataclass(frozen=True, slots=True)
class RunSnapshot:
    """Read-only view of an active agent run."""

    run_id: str
    conversation_id: str
    last_seq: int
    status: str


@dataclass(frozen=True, slots=True)
class RunResult:
    """Root completion plus artifacts and usage aggregated across its execution tree."""

    run_id: str
    conversation_id: str
    root: ExecutionResult
    usage: TokenUsage
    artifacts: tuple[FileOutputPayload, ...]
    executions: tuple[tuple[str, ExecutionResult], ...]

    @property
    def status(self) -> str:
        return self.root.status

    @property
    def output(self) -> str | None:
        return self.root.output

    def raise_for_status(self) -> None:
        self.root.raise_for_status()


@dataclass(frozen=True, slots=True)
class RunAdditions:
    """What an extension adds to one root run.

    Attributes:
        skills: Granted to the root agent for this run only.
        opening_events: Published in order inside the run, before its first
            message.
    """

    skills: tuple[Skill, ...] = ()
    opening_events: tuple[AgentEvent, ...] = ()


__all__ = [
    "AgentRunRequest", "QueuedMessage", "RunAdditions", "RunAttachment", "RunPolicy", "RunResult", "RunSnapshot",
    "SequencedEvent",
]
