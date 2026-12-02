"""Process-scoped run admission, task ownership, and channel-neutral handles."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4
from integrations import IntegrationConnectionCache

from agents import AgentProfile
from artifacts import ArtifactStore
from conversations import ConversationStore
from browser import BrowserRuntime
from events import AgentEvent, ErrorPayload, StopRequestedError
from agent_core import ExecutionResult
from settings import SettingsReader

from ._extensions import RunExtension
from ._factory import AgentFactory
from ._models import AgentRunRequest, QueuedMessage, RunResult, RunSnapshot, SequencedEvent
from ._runner import AgentRunner
from ._session import RunSession

logger = logging.getLogger(__name__)

_SHUTDOWN_TIMEOUT = 5.0


class RunConflictError(RuntimeError):
    """A conversation already belongs to another active run."""


class AgentRuntimeClosedError(RuntimeError):
    """The runtime has stopped accepting runs."""


class AttachmentsWhileRunningError(ValueError):
    """Files cannot be queued for an agent that is already working."""


@dataclass(slots=True)
class _ActiveRun:
    session: RunSession
    task: asyncio.Task[RunResult] | None = None
    started: bool = False


class RunHandle:
    """Observe and control a run without owning its background task."""

    def __init__(self, run: _ActiveRun) -> None:
        self._run = run
        self._session = run.session

    @property
    def run_id(self) -> str:
        return self._session.run_id

    @property
    def conversation_id(self) -> str:
        return self._session.conversation_id

    def snapshot(self) -> RunSnapshot:
        return self._session.snapshot()

    def events(self, after_seq: int = 0) -> AsyncGenerator[SequencedEvent, None]:
        return self._session.events.stream(after_seq)

    def sequence_for_event(self, event_id: str) -> int | None:
        return self._session.events.sequence(event_id)

    async def wait(self) -> RunResult:
        task = self._run.task
        if task is None:
            raise RuntimeError("Run task has not been started")
        # Cancelling a subscriber's wait must never cancel runtime-owned work.
        return await asyncio.shield(task)

    def stop(self) -> None:
        self._session.stop_event.set()

    def cancel(self) -> None:
        """Explicit owner cancellation, used when an owning routine is cancelled."""
        self.stop()
        if self._run.started and self._run.task is not None and not self._run.task.done():
            self._run.task.cancel()

    def nudge(self, message: str, *, execution_id: str | None = None) -> str:
        return self._session.nudge(message, execution_id)

    def remove_nudge(self, nudge_id: str) -> bool:
        """Remove a queued root message. Returns False when the agent already read it."""
        return self._session.remove_root_message(nudge_id)


class AgentRuntime:
    """Own interactive and routine runs independently of their observers."""

    def __init__(
        self,
        *,
        factory: AgentFactory,
        settings: SettingsReader,
        resolve_profile: Callable[[str | None], AgentProfile],
        conversations: ConversationStore,
        artifacts: ArtifactStore,
        browser_runtime: BrowserRuntime,
        integration_cache: IntegrationConnectionCache,
        container_home: Path,
        max_parallel_tools: int,
        spill_dir: Path,
        extensions: Sequence[RunExtension] = (),
    ) -> None:
        self._resolve_profile = resolve_profile
        self.conversations = conversations
        self._artifacts = artifacts
        self._browser = browser_runtime
        self._runner = AgentRunner(
            factory=factory, conversation_files=conversations.files, settings=settings,
            browser_runtime=browser_runtime, container_home=container_home,
            max_parallel_tools=max_parallel_tools, spill_dir=spill_dir,
        )
        self._extensions = tuple(extensions)
        self._integration_cache = integration_cache
        self._active_by_conversation: dict[str, _ActiveRun] = {}
        self._runs_by_id: dict[str, _ActiveRun] = {}
        self._closed = False
        self._run_observers: set[Callable[[RunHandle], None]] = set()
        self._event_observers: set[Callable[[str, AgentEvent], None]] = set()

    def resolve_profile(self, profile_id: str | None) -> AgentProfile:
        """Return the profile a run would use, or raise ValueError when it is missing or cannot run."""
        return self._resolve_profile(profile_id)

    async def start(self, request: AgentRunRequest) -> RunHandle:
        if self._closed:
            raise AgentRuntimeClosedError("Agent runtime is closed")
        if not request.conversation_id:
            raise ValueError("conversation_id is required")
        if request.conversation_id in self._active_by_conversation:
            raise RunConflictError(f"Conversation '{request.conversation_id}' already has an active run")
        profile = self._resolve_profile(request.profile_id)
        # Reserve before the first await so concurrent starts cannot both enter.
        session = RunSession(
            request, f"run_{uuid4().hex}", self.conversations, self._artifacts,
            profile=profile, integration_connections=self._integration_cache.snapshot(),
            event_observers=self._event_observers,
        )
        run = _ActiveRun(session)
        self._active_by_conversation[session.conversation_id] = run
        self._runs_by_id[session.run_id] = run
        run.task = asyncio.create_task(self._drive(run), name=f"agent-run-{session.run_id[4:12]}")
        handle = RunHandle(run)
        for observer in tuple(self._run_observers):
            try:
                observer(handle)
            except Exception:
                logger.exception("Run observer failed")
        return handle

    @contextmanager
    def observe_runs(self, on_start: Callable[[RunHandle], None]) -> Iterator[tuple[RunHandle, ...]]:
        """Observe new runs and capture the currently active handles atomically."""
        self._run_observers.add(on_start)
        try:
            yield tuple(RunHandle(run) for run in self._active_by_conversation.values())
        finally:
            self._run_observers.discard(on_start)

    async def send(self, request: AgentRunRequest) -> RunHandle | QueuedMessage:
        """Send a user message: queue it for a working agent, or start a run."""
        while True:
            run = self._active_by_conversation.get(request.conversation_id)
            if run is None:
                return await self.start(request)
            session = run.session
            if session.accepts_root_messages():
                if request.attachments:
                    raise AttachmentsWhileRunningError("Files can be sent after the agent finishes.")
                nudge_id = session.queue_root_message(request.message, request.context, request.model_text)
                return QueuedMessage(nudge_id, session.run_id)
            assert run.task is not None  # start() creates the task before returning.
            await asyncio.wait({run.task})

    def observe_events(self, handler: Callable[[str, AgentEvent], None]) -> Callable[[], None]:
        """Call handler with the conversation ID and each event any run publishes.

        Returns a function that stops observing.
        """
        self._event_observers.add(handler)
        return lambda: self._event_observers.discard(handler)

    def get(self, run_id: str) -> RunHandle | None:
        run = self._runs_by_id.get(run_id)
        return RunHandle(run) if run is not None else None

    def active_for_conversation(self, conversation_id: str) -> RunHandle | None:
        run = self._active_by_conversation.get(conversation_id)
        return RunHandle(run) if run is not None else None

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        runs = tuple(self._runs_by_id.values())
        for run in runs:
            run.session.stop_event.set()
        tasks = tuple(run.task for run in runs if run.task is not None and not run.task.done())
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=_SHUTDOWN_TIMEOUT)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

        try:
            await self.conversations.close()
        finally:
            await self._browser.close()

    async def _drive(self, run: _ActiveRun) -> RunResult:
        run.started = True
        session = run.session
        root = ExecutionResult("stopped")
        ran: list[RunExtension] = []
        try:
            async with session:
                root = await self._run_root(session, ran)
                self._end_extensions(session, ran, root, publish=True)
        except (asyncio.CancelledError, StopRequestedError):
            root = ExecutionResult("stopped")
        except Exception as exc:
            root = self._failure(session, exc)
        finally:
            session.return_unread()
            try:
                self._end_extensions(session, ran, root, publish=False)
            finally:
                self._active_by_conversation.pop(session.conversation_id, None)
                self._runs_by_id.pop(session.run_id, None)
        return session.finish(root)

    async def _run_root(self, session: RunSession, ran: list[RunExtension]) -> ExecutionResult:
        try:
            for extension in self._extensions:
                additions = await extension.before_run(session.request, session)
                ran.append(extension)
                if additions is not None:
                    session.additions.append(additions)
            session.root_context.control.check_stop()
            return await self._runner.run(session.request, session)
        except (asyncio.CancelledError, StopRequestedError):
            return ExecutionResult("stopped")
        except Exception as exc:
            return self._failure(session, exc)

    def _end_extensions(
        self, session: RunSession, ran: list[RunExtension], root: ExecutionResult, *, publish: bool,
    ) -> None:
        shutting_down = self._closed and root.status == "stopped"
        while ran:
            extension = ran.pop(0)
            try:
                events = extension.after_run(session.request, session, root, shutting_down=shutting_down)
            except Exception:
                logger.exception("Run extension failed at the end of run %s", session.run_id)
                continue
            if publish:
                for event in events:
                    session.root_context.publish(event)

    @staticmethod
    def _failure(session: RunSession, exc: Exception) -> ExecutionResult:
        logger.exception("Agent run failed: %s", session.run_id)
        if not any(
            isinstance(record.event.payload, ErrorPayload) and record.event.depth in (None, 0)
            for record in session.events.records
        ):
            session.events.add_event(
                AgentEvent(
                    payload=ErrorPayload(
                        type="error",
                        message="An error occurred while processing your message.",
                    )
                )
            )
        return ExecutionResult("error", error=str(exc))


__all__ = ["AgentRuntime", "AgentRuntimeClosedError", "AttachmentsWhileRunningError", "RunConflictError", "RunHandle"]
