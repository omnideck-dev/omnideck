"""Models for conversation state and persistence."""

from __future__ import annotations

from typing import Any, TypedDict

from pydantic import BaseModel


class BrowserTabSnapshot(TypedDict):
    """One tab's latest snapshot as persisted in browser_tabs.json."""

    tab_id: str
    url: str
    title: str
    screenshot: str
    agent_id: str | None
    timestamp: str


class TerminalEntry(TypedDict):
    """One command's running/completed record as persisted in terminal.json."""

    cmd_id: str
    cmd: str
    status: str
    stdout: str | None
    stderr: str | None
    exit_code: int | None
    agent_id: str
    timestamp: str


class ConversationResumeState(BaseModel):
    """Persisted conversation and workspace state used when resuming."""

    events: list[dict[str, Any]]
    browser_tabs: list[BrowserTabSnapshot]
    terminal: dict[str, list[TerminalEntry]]
    preview_state: dict[str, Any]
    profile_id: str | None


class ConversationSummary(BaseModel):
    """Summary of a conversation for listing in the UI."""

    conversation_id: str
    first_message: str = ""
    title: str = ""  # Auto-generated title (max 60 chars)
    started_at: str = ""
    turn_count: int = 0
    pinned: bool = False  # User-pinned to the top of the sidebar
    folder_id: str | None = None  # Custom folder this chat belongs to, if any


class ConversationChange(BaseModel):
    """A chat's listing after a change: active, archived, or gone when summary is None."""

    conversation_id: str
    summary: ConversationSummary | None = None
    archived: bool = False


class Folder(BaseModel):
    """A user-created folder for grouping conversations in the sidebar."""

    id: str
    name: str
    icon: str = "bi-folder"  # Bootstrap icon class shown beside the folder name
    order: int = 0  # Sort position among folders (lower shows first)
    created_at: str = ""
