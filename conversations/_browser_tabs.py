"""Latest-per-tab browser snapshot sidecar for a conversation.

Browser screenshots are UI state, not conversation history: the preview
panel only ever shows the most recent snapshot of each tab, so persisting
every screenshot into the append-only event log just bloats it with
base64 (real logs were >90% pixels). Instead, the latest snapshot per tab
lives in an overwrite-in-place ``browser_tabs.json`` next to the
conversation — same pattern as the preview-panel state.
"""

from __future__ import annotations

import logging

from events import AgentEvent, BrowserScreenshotPayload

from ._models import BrowserTabSnapshot
from ._store import ConversationFiles

logger = logging.getLogger(__name__)

class BrowserTabsWriter:
    """Conversation observer that keeps browser_tabs.json current.

    A screenshot-bearing event overwrites its tab's entry, so the file always
    holds exactly the latest snapshot per tab. A screenshot-less event is
    reconcile-only (e.g. emitted after a tab closes, which has no page to
    capture): it carries just the open-tab set and prunes snapshots for tabs
    that have since closed. The existing file is loaded once on first write so
    tabs from earlier turns survive.
    """

    def __init__(self, files: ConversationFiles, conversation_id: str) -> None:
        self._files = files
        self._conversation_id = conversation_id
        self._tabs: dict[str, BrowserTabSnapshot] | None = None

    def handle_event(self, event: AgentEvent) -> None:
        """Record a browser_screenshot event; ignore everything else."""
        payload = event.payload
        if not isinstance(payload, BrowserScreenshotPayload):
            return
        try:
            if self._tabs is None:
                self._tabs = self._files.load_browser_tab_map(self._conversation_id)
            shot = payload.screenshot
            has_shot = shot is not None
            if shot is not None and payload.tab_id is not None:
                tab_id = str(payload.tab_id)
                self._tabs[tab_id] = {
                    "tab_id": tab_id,
                    "url": payload.url,
                    "title": payload.title,
                    "screenshot": shot,
                    "agent_id": event.agent_id,
                    "timestamp": event.timestamp.isoformat(),
                }
            # Reconcile against the live open-tab set so snapshots for tabs that
            # have since closed are pruned instead of lingering. The set comes
            # straight from the live page list, so a tab that's still open is
            # always in it and its fresh snapshot survives; one that has closed
            # is dropped here.
            if payload.open_tab_ids is not None:
                keep = {str(t) for t in payload.open_tab_ids}
                self._tabs = {k: v for k, v in self._tabs.items() if k in keep}
            elif not has_shot:
                # Nothing to record and no open-tab set to reconcile against.
                return
            self._files.save_browser_tabs(self._conversation_id, self._tabs)
        except Exception:  # pragma: no cover - defensive
            logger.exception(
                "Failed to update browser tabs for '%s'", self._conversation_id,
            )


__all__ = ["BrowserTabsWriter"]
