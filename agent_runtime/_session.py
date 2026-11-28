"""Run-owned execution controls, history resources, event replay, and completion."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import AsyncExitStack
from uuid import uuid4
from integrations import ConnectionSnapshot

from artifacts import ArtifactStore, ArtifactsIndexWriter
from conversations import BrowserTabsWriter, ConversationScope, ConversationStore, EventsLogWriter, TerminalWriter
from conversations import ConversationHistory
from events import (
    AgentEvent, ExecutionControl, FileOutputPayload, GoalQuestionContext, NudgeQueuedPayload, NudgeRemovedPayload,
    TurnEndPayload,
)
from llm import TokenUsage
from agent_core import ExecutionContext, ExecutionResult, get_execution_context

from agents import AgentProfile

from ._factory import profile_agent_name
from ._models import AgentRunRequest, RunAdditions, RunResult, RunSnapshot, SequencedEvent

logger = logging.getLogger(__name__)


class InvalidRunCursorError(ValueError):
    """A replay cursor is outside the available run event sequence."""


class RunSession:
    """Own one accepted run and every execution underneath its root."""

    def __init__(
        self, request: AgentRunRequest, run_id: str, conversations: ConversationStore, artifacts: ArtifactStore,
        *, profile: AgentProfile, integration_connections: ConnectionSnapshot = (),
        event_observers: set[Callable[[str, AgentEvent], None]] | None = None,
    ) -> None:
        self._event_observers = event_observers if event_observers is not None else set()
        self.integration_connections = integration_connections
        self.profile = profile
        self.request = request
        self.run_id = run_id
        self.conversation_id = request.conversation_id
        self._conversations = conversations
        self._artifact_store = artifacts
        self.conversation: ConversationScope | None = None
        self.stop_event = asyncio.Event()
        self.history: ConversationHistory | None = None
        self.records: list[SequencedEvent] = []
        self.event_sequences: dict[str, int] = {}
        self.waiters: set[asyncio.Event] = set()
        self.task: asyncio.Task[RunResult] | None = None
        self.result: RunResult | None = None
        self.completed = False
        self.started = False
        self._terminal_sent = False
        self._attached = False
        self._resources = AsyncExitStack()
        self._artifacts: list[FileOutputPayload] = []
        self._results: dict[str, ExecutionResult] = {}
        self.additions: list[RunAdditions] = []
        # Preserve the dotted identity contract used by persisted conversation readers.
        self.root_context = ExecutionContext(
            execution_id=f"root.agent.{uuid4().hex}",
            agent_name=profile_agent_name(profile),
            conversation_id=self.conversation_id,
            run_id=run_id,
            event_sink=self,
            control=ExecutionControl(self.stop_event),
        )
        self.executions: dict[str, ExecutionContext] = {self.root_context.execution_id: self.root_context}

    async def __aenter__(self) -> RunSession:
        try:
            self.conversation = await self._resources.enter_async_context(self._conversations.acquire(
                self.conversation_id, transient=self.request.policy.conversation_lifetime == "run",
            ))
            self.history = self.conversation.history
            observers = [
                EventsLogWriter(self._conversations.files, self.conversation_id).handle_event,
                BrowserTabsWriter(self._conversations.files, self.conversation_id).handle_event,
                TerminalWriter(self._conversations.files, self.conversation_id).handle_event,
                ArtifactsIndexWriter(self._artifact_store, self.conversation_id).handle_event,
            ]
            # Exit-stack ordering: detach all observers before the first await;
            # drain their pending tasks before conversation resource cleanup.
            self._resources.push_async_callback(self.history.drain_observers)
            for observer in [*observers, self._record]:
                self.history.subscribe(observer)
            self._attached = True
            self._resources.callback(self._detach, [*observers, self._record])
            return self
        except BaseException:
            await self._resources.aclose()
            raise

    async def __aexit__(self, *exc: object) -> None:
        await self._resources.aclose()

    def _detach(self, observers: list[Callable[[AgentEvent], object]]) -> None:
        self._attached = False
        if self.history is not None:
            for observer in observers:
                self.history.unsubscribe(observer)

    def add_event(self, event: AgentEvent) -> None:
        """Canonical agent core event destination; history fans out to writers and replay."""
        if self.history is not None and self._attached:
            self.history.add_event(event)
        else:
            self._record(event)

    def subscribe(self, handler: Callable[[AgentEvent], object]) -> None:
        if self.history is None:
            raise RuntimeError("Run history is not prepared")
        self.history.subscribe(handler)

    def unsubscribe(self, handler: Callable[[AgentEvent], object]) -> None:
        if self.history is not None:
            self.history.unsubscribe(handler)

    def _record(self, event: AgentEvent) -> None:
        if self.completed:
            return
        if event.payload.type == "turn_end":
            # Only this session owns the root terminal event, including when a
            # misbehaving supplied runner tries to publish one prematurely.
            if not self._terminal_sent:
                return
            if self.records and self.records[-1].event.payload.type == "turn_end":
                return
        seq = len(self.records) + 1
        self.records.append(SequencedEvent(self.run_id, seq, event))
        self.event_sequences[event.id] = seq
        if isinstance(event.payload, FileOutputPayload):
            self._artifacts.append(event.payload)
        for waiter in tuple(self.waiters):
            waiter.set()
        for observer in tuple(self._event_observers):
            try:
                observer(self.conversation_id, event)
            except Exception:
                logger.exception("Event observer failed for run %s", self.run_id)

    def end_events(self) -> None:
        if not self._terminal_sent:
            self._terminal_sent = True
            self.add_event(AgentEvent(payload=TurnEndPayload(type="turn_end")))

    def require_parent(self, parent: ExecutionContext) -> None:
        if self.executions.get(parent.execution_id) is not parent or get_execution_context() is not parent:
            raise RuntimeError("Spawn tool is only valid inside its owning parent execution")

    def create_child(self, parent: ExecutionContext, agent_name: str) -> ExecutionContext:
        self.require_parent(parent)
        parent.control.check_stop()

        child = ExecutionContext(
            execution_id=f"{parent.execution_id}.agent.{uuid4().hex}",
            agent_name=agent_name,
            conversation_id=self.conversation_id,
            run_id=self.run_id,
            event_sink=self,
            control=ExecutionControl(self.stop_event),
            parent_execution_id=parent.execution_id,
            ancestors=parent.frames,
        )
        self.executions[child.execution_id] = child
        return child

    def finish_execution(self, execution: ExecutionContext, result: ExecutionResult) -> None:
        self.executions.pop(execution.execution_id, None)
        self._results[execution.execution_id] = result

    def nudge(self, message: str, execution_id: str | None = None) -> str:
        """Queue a message for any execution in this run and return its nudge ID."""
        target = self.executions.get(execution_id or self.root_context.execution_id)
        if target is None or self.completed:
            raise ValueError("No active execution with that identity in this run")
        return target.control.nudge(message)

    def accepts_root_messages(self) -> bool:
        """Whether a message queued now will reach the root agent."""
        return (
            not self.completed and not self.stop_event.is_set()
            and self.root_context.execution_id in self.executions
            and self.root_context.control.accepting_nudges
        )

    def queue_root_message(
        self, message: str, context: tuple[GoalQuestionContext, ...] = (), model_text: str | None = None,
    ) -> str:
        """Queue a user message for the root agent and announce it to watchers."""
        nudge_id = self.root_context.control.nudge(message, context=context, model_text=model_text)
        self.add_event(AgentEvent(payload=NudgeQueuedPayload(
            type="nudge_queued", nudge_id=nudge_id, content=message, context=list(context),
        )))
        return nudge_id

    def remove_root_message(self, nudge_id: str) -> bool:
        """Remove a queued root message the agent has not read yet."""
        if not self.root_context.control.remove_nudge(nudge_id):
            return False
        self.add_event(AgentEvent(payload=NudgeRemovedPayload(type="nudge_removed", nudge_id=nudge_id, reason="removed")))
        return True

    def return_unread(self) -> None:
        """Close the root queue and hand every unread message back to its sender."""
        for message in self.root_context.control.return_unread():
            if message.nudge_id is not None:
                self.add_event(AgentEvent(payload=NudgeRemovedPayload(
                    type="nudge_removed", nudge_id=message.nudge_id, reason="returned",
                )))

    def finish(self, root: ExecutionResult) -> RunResult:
        self.end_events()
        self.executions.clear()
        self._results.setdefault(self.root_context.execution_id, root)
        totals = {
            name: sum(getattr(result.usage, name) for result in self._results.values())
            for name in TokenUsage.model_fields
        }
        self.result = RunResult(
            self.run_id,
            self.conversation_id,
            root,
            TokenUsage(**totals),
            tuple(self._artifacts),
            tuple(self._results.items()),
        )
        self.completed = True
        for waiter in tuple(self.waiters):
            waiter.set()
        return self.result

    def snapshot(self) -> RunSnapshot:
        return RunSnapshot(
            self.run_id, self.conversation_id, len(self.records), self.result.status if self.result else "running"
        )

    def events(self, after_seq: int = 0) -> AsyncGenerator[SequencedEvent, None]:
        if after_seq < 0 or after_seq > len(self.records):
            raise InvalidRunCursorError(f"Cursor {after_seq} is invalid for run '{self.run_id}'")
        return self._iterate(after_seq)

    async def _iterate(self, after_seq: int) -> AsyncGenerator[SequencedEvent, None]:
        wake = asyncio.Event()
        self.waiters.add(wake)
        next_seq = after_seq + 1
        try:
            while True:
                wake.clear()
                while next_seq <= len(self.records):
                    record = self.records[next_seq - 1]
                    next_seq += 1
                    yield record
                if self.completed:
                    return
                await wake.wait()
        finally:
            self.waiters.discard(wake)
