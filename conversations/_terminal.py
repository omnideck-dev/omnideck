"""Per-agent terminal transcript sidecar for a conversation.

The terminal panel is UI state, not conversation history: the model-facing
record of a command lives in its tool_result event, and the panel shows at
most the last 50 commands per agent. So instead of appending every command's
output to the event log forever, the merged transcript lives in an
overwrite-in-place ``terminal.json`` — same pattern as the browser-tab
snapshots.

Streaming chunks never touch disk: the completed event carries the full
joined output, so only the running/completed pair is recorded.
"""

from __future__ import annotations

import logging

from events import AgentEvent

from ._store import ConversationFiles, TerminalEntry

logger = logging.getLogger(__name__)

# Mirrors the UI's transcript ceiling — entries beyond this are never shown.
_MAX_ENTRIES_PER_AGENT = 50


class TerminalWriter:
    """Conversation observer that keeps terminal.json current.

    A command's ``running`` event opens its entry; ``completed`` replaces it
    with the full output (matching how the UI merges). ``streaming`` chunks
    are ignored — they're live-display only. Entries are capped per agent at
    the UI's transcript ceiling.
    """

    def __init__(self, files: ConversationFiles, conversation_id: str) -> None:
        self._files = files
        self._conversation_id = conversation_id
        self._transcripts: dict[str, list[TerminalEntry]] | None = None

    def handle_event(self, event: AgentEvent) -> None:
        """Record a terminal_output running/completed event; ignore the rest."""
        if event.payload.type != "terminal_output":
            return
        payload = event.payload.model_dump()
        if payload["status"] == "streaming":
            return
        agent_id = event.agent_id or ""
        try:
            if self._transcripts is None:
                self._transcripts = self._files.load_terminal(self._conversation_id)
            entry: TerminalEntry = {
                "cmd_id": payload["cmd_id"],
                "cmd": payload["cmd"],
                "status": payload["status"],
                "stdout": payload["stdout"],
                "stderr": payload["stderr"],
                "exit_code": payload["exit_code"],
                "agent_id": agent_id,
                "timestamp": event.timestamp.isoformat(),
            }
            lines = self._transcripts.setdefault(agent_id, [])
            idx = next(
                (i for i, e in enumerate(lines) if e.get("cmd_id") == entry["cmd_id"]),
                None,
            )
            if idx is None:
                lines.append(entry)
            else:
                lines[idx] = entry
            if len(lines) > _MAX_ENTRIES_PER_AGENT:
                del lines[: len(lines) - _MAX_ENTRIES_PER_AGENT]
            self._files.save_terminal(self._conversation_id, self._transcripts)
        except Exception:  # pragma: no cover - defensive
            logger.exception(
                "Failed to update terminal transcript for '%s'", self._conversation_id,
            )


__all__ = ["TerminalWriter"]
