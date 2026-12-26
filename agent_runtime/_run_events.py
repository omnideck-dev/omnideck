"""The event sink of one run and its numbered replay stream."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager

from conversations import ConversationHistory
from events import AgentEvent, FileOutputPayload, TurnEndPayload

from ._models import SequencedEvent

logger = logging.getLogger(__name__)


class InvalidRunCursorError(ValueError):
    """A replay cursor is outside the available run event sequence."""


class RunEvents:
    """Number every event of one run for replay and hand it to the run's observers."""

    def __init__(
        self, run_id: str, conversation_id: str, observers: set[Callable[[str, AgentEvent], None]],
    ) -> None:
        self._run_id = run_id
        self._conversation_id = conversation_id
        self._observers = observers
        self._history: ConversationHistory | None = None
        self._waiters: set[asyncio.Event] = set()
        self._sequences: dict[str, int] = {}
        self._artifacts: list[FileOutputPayload] = []
        self._terminal_sent = False
        self._closed = False
        self.records: list[SequencedEvent] = []

    @property
    def artifacts(self) -> tuple[FileOutputPayload, ...]:
        return tuple(self._artifacts)

    def attach(self, history: ConversationHistory) -> None:
        """Send events through the history, which saves them and hands them back to ``record``."""
        self._history = history

    def detach(self) -> None:
        self._history = None

    def add_event(self, event: AgentEvent) -> None:
        if self._history is not None:
            self._history.add_event(event)
        else:
            self.record(event)

    def record(self, event: AgentEvent) -> None:
        if self._closed:
            return
        if event.payload.type == "turn_end":
            if not self._terminal_sent:
                return
            if self.records and self.records[-1].event.payload.type == "turn_end":
                return
        seq = len(self.records) + 1
        self.records.append(SequencedEvent(self._run_id, seq, event))
        self._sequences[event.id] = seq
        if isinstance(event.payload, FileOutputPayload):
            self._artifacts.append(event.payload)
        self._wake()
        for observer in tuple(self._observers):
            try:
                observer(self._conversation_id, event)
            except Exception:
                logger.exception("Event observer failed for run %s", self._run_id)

    def end(self) -> None:
        """Publish the run's single end marker."""
        if not self._terminal_sent:
            self._terminal_sent = True
            self.add_event(AgentEvent(payload=TurnEndPayload(type="turn_end")))

    def close(self) -> None:
        """Stop recording and let every stream finish."""
        self._closed = True
        self._wake()

    def sequence(self, event_id: str) -> int | None:
        return self._sequences.get(event_id)

    def stream(self, after_seq: int = 0) -> AsyncGenerator[SequencedEvent, None]:
        if after_seq < 0 or after_seq > len(self.records):
            raise InvalidRunCursorError(f"Cursor {after_seq} is invalid for run '{self._run_id}'")
        return self._iterate(after_seq)

    def _wake(self) -> None:
        for waiter in tuple(self._waiters):
            waiter.set()

    async def _iterate(self, after_seq: int) -> AsyncGenerator[SequencedEvent, None]:
        wake = asyncio.Event()
        self._waiters.add(wake)
        next_seq = after_seq + 1
        try:
            while True:
                wake.clear()
                while next_seq <= len(self.records):
                    record = self.records[next_seq - 1]
                    next_seq += 1
                    yield record
                if self._closed:
                    return
                await wake.wait()
        finally:
            self._waiters.discard(wake)


class ChildEvents:
    """A sub agent's sink: the run gets each event first, then the sub agent's own history."""

    def __init__(self, run: RunEvents, history: ConversationHistory) -> None:
        self._run = run
        self._history = history
        self._children = 0
        self._timeout: asyncio.Timeout | None = None
        self._seconds = 0.0

    @asynccontextmanager
    async def watch(self, seconds: float) -> AsyncIterator[asyncio.Timeout]:
        self._seconds = seconds
        try:
            async with asyncio.timeout(seconds) as timeout:
                self._timeout = timeout
                yield timeout
        finally:
            self._timeout = None

    @contextmanager
    def wait_for_child(self) -> Iterator[None]:
        self._children += 1
        self._reset()
        try:
            yield
        finally:
            self._children -= 1
            self._reset()

    def _reset(self) -> None:
        if self._timeout is not None and not self._timeout.expired():
            self._timeout.reschedule(None if self._children else asyncio.get_running_loop().time() + self._seconds)

    def add_event(self, event: AgentEvent) -> None:
        self._reset()
        self._run.add_event(event)
        self._history.add_event(event)


__all__ = ["ChildEvents", "InvalidRunCursorError", "RunEvents"]
