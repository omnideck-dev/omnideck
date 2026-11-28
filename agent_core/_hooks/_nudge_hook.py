"""NudgeHook — drains queued nudge messages and injects them into history."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from events import AgentEvent, ExecutionControl

logger = logging.getLogger(__name__)


class NudgeHook:
    """Drains queued nudge messages and injects them into the conversation history.

    The hook drains its execution's nudge queue before each model call.
    """

    def __init__(self, control: ExecutionControl, publish: Callable[[AgentEvent], None]) -> None:
        self._control = control
        self._publish = publish

    async def before_model(self, history: Any, iteration: int, agent_name: str) -> None:
        """Publish any queued nudge messages as a user message event."""
        nudges = self._control.drain_nudges()
        for message in nudges:
            model_text = self._control.model_texts.pop(message.nudge_id, None) if message.nudge_id else None
            self._publish(AgentEvent(payload=message, model_text=model_text))
        if nudges:
            logger.info("Injected %d nudge(s) for agent '%s'", len(nudges), agent_name)
