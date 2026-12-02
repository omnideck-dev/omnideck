"""One accepted run: its chat resources, root message queue, and completion."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any
from uuid import uuid4
from integrations import ConnectionSnapshot

from artifacts import ArtifactStore, ArtifactsIndexWriter
from conversations import BrowserTabsWriter, ConversationScope, ConversationStore, EventsLogWriter, TerminalWriter
from conversations import ConversationHistory
from events import AgentEvent, ExecutionControl, GoalQuestionContext, NudgeQueuedPayload, NudgeRemovedPayload
from agent_core import ExecutionContext, ExecutionResult

from agents import AgentProfile

from ._executions import RunExecutions
from ._factory import profile_agent_name
from ._models import AgentRunRequest, RunAdditions, RunResult, RunSnapshot
from ._run_events import RunEvents


class RunSession:
    """Own one accepted run: its chat, its root message queue and its result."""

    def __init__(
        self, request: AgentRunRequest, run_id: str, conversations: ConversationStore, artifacts: ArtifactStore,
        *, profile: AgentProfile, integration_connections: ConnectionSnapshot,
        event_observers: set[Callable[[str, AgentEvent], None]],
    ) -> None:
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
        self._result: RunResult | None = None
        self._completed = False
        self._resources = AsyncExitStack()
        self.additions: list[RunAdditions] = []
        self.events = RunEvents(run_id, self.conversation_id, event_observers)
        # Preserve the dotted identity contract used by persisted conversation readers.
        root = ExecutionContext(
            execution_id=f"root.agent.{uuid4().hex}",
            agent_name=request.policy.agent_name or profile_agent_name(profile),
            conversation_id=self.conversation_id,
            run_id=run_id,
            event_sink=self.events,
            control=ExecutionControl(self.stop_event),
        )
        self.executions = RunExecutions(root, self.events, self.stop_event)

    @property
    def root_context(self) -> ExecutionContext:
        return self.executions.root

    def check_stop(self) -> None:
        self.root_context.control.check_stop()

    def chat_events(self) -> list[dict[str, Any]]:
        if self.history is None:
            raise RuntimeError("The run has not opened its chat")
        return self.history.scoped_events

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
            for observer in [*observers, self.events.record]:
                self.history.subscribe(observer)
            self.events.attach(self.history)
            self._resources.callback(self._detach, [*observers, self.events.record])
            return self
        except BaseException:
            await self._resources.aclose()
            raise

    async def __aexit__(self, *exc: object) -> None:
        await self._resources.aclose()

    def _detach(self, observers: list[Callable[[AgentEvent], object]]) -> None:
        self.events.detach()
        if self.history is not None:
            for observer in observers:
                self.history.unsubscribe(observer)

    def nudge(self, message: str, execution_id: str | None = None) -> str:
        """Queue a message for any execution in this run and return its nudge ID."""
        target = self.executions.running.get(execution_id or self.root_context.execution_id)
        if target is None or self._completed:
            raise ValueError("No active execution with that identity in this run")
        return target.control.nudge(message)

    def accepts_root_messages(self) -> bool:
        """Whether a message queued now will reach the root agent."""
        return (
            not self._completed and not self.stop_event.is_set()
            and self.root_context.execution_id in self.executions.running
            and self.root_context.control.accepting_nudges
        )

    def queue_root_message(
        self, message: str, context: tuple[GoalQuestionContext, ...] = (), model_text: str | None = None,
    ) -> str:
        """Queue a user message for the root agent and announce it to watchers."""
        nudge_id = self.root_context.control.nudge(message, context=context, model_text=model_text)
        self.events.add_event(AgentEvent(payload=NudgeQueuedPayload(
            type="nudge_queued", nudge_id=nudge_id, content=message, context=list(context),
        )))
        return nudge_id

    def remove_root_message(self, nudge_id: str) -> bool:
        """Remove a queued root message the agent has not read yet."""
        if not self.root_context.control.remove_nudge(nudge_id):
            return False
        self.events.add_event(AgentEvent(payload=NudgeRemovedPayload(type="nudge_removed", nudge_id=nudge_id, reason="removed")))
        return True

    def return_unread(self) -> None:
        """Close the root queue and hand every unread message back to its sender."""
        for message in self.root_context.control.return_unread():
            if message.nudge_id is not None:
                self.events.add_event(AgentEvent(payload=NudgeRemovedPayload(
                    type="nudge_removed", nudge_id=message.nudge_id, reason="returned",
                )))

    def finish(self, root: ExecutionResult) -> RunResult:
        self.events.end()
        usage, results = self.executions.close(root)
        self._result = RunResult(self.run_id, self.conversation_id, root, usage, self.events.artifacts, results)
        self._completed = True
        self.events.close()
        return self._result

    def snapshot(self) -> RunSnapshot:
        return RunSnapshot(
            self.run_id, self.conversation_id, len(self.events.records), self._result.status if self._result else "running"
        )
