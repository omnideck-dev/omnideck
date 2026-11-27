"""Persistence layer for conversation data.

All conversation data is stored under per-conversation subdirectories of one
root folder::

    {root}/{conv_id}/
        events.jsonl      # append-only event log (source of truth)
        metadata.json     # title, preview state, loaded skills
        browser_tabs.json # latest snapshot per browser tab
        terminal.json     # recent terminal commands per agent

Folders are pure metadata: their definitions live in one ``_folders.json``
beside the conversation directories, and each conversation records which
folder it belongs to via a ``folder_id`` in its own metadata.json.
"""

from __future__ import annotations

import json
import logging
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

from ._models import ConversationChange, ConversationSummary, Folder

logger = logging.getLogger(__name__)

_ARCHIVE_DIRNAME = "_archived"
_FOLDERS_FILENAME = "_folders.json"
_BROWSER_TABS_FILENAME = "browser_tabs.json"
_TERMINAL_FILENAME = "terminal.json"
_MAX_FOLDER_NAME_LEN = 40
_DEFAULT_FOLDER_ICON = "bi-folder"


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


def is_root_user_message(event: dict[str, Any]) -> bool:
    """Whether a persisted event opens or nudges a turn of the root agent."""
    return event.get("type") == "user_message" and (event.get("agent_id") or "").count(".") == 2


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _write_json_atomic(path: Path, data: object, *, indent: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=indent), encoding="utf-8")
    tmp.replace(path)


def _summarize_conversation(entry: Path) -> ConversationSummary | None:
    events_path = entry / "events.jsonl"
    if not events_path.exists():
        return None
    first_msg = ""
    turn_count = 0
    first_event_ts = ""
    with events_path.open(encoding="utf-8") as f:
        for raw in f:
            if not raw.strip():
                continue
            e = json.loads(raw)
            if not first_event_ts:
                first_event_ts = e.get("timestamp", "") or ""
            if is_root_user_message(e):
                turn_count += 1
                if not first_msg:
                    first_msg = e.get("content", "") or ""
    if len(first_msg) > 200:
        first_msg = first_msg[:200] + "..."
    started_at = first_event_ts or datetime.fromtimestamp(
        events_path.stat().st_mtime, tz=UTC,
    ).isoformat()

    metadata = _read_json_dict(entry / "metadata.json")
    return ConversationSummary(
        conversation_id=entry.name,
        first_message=first_msg,
        title=metadata.get("title", ""),
        started_at=started_at,
        turn_count=turn_count,
        pinned=bool(metadata.get("pinned", False)),
        folder_id=metadata.get("folder_id") or None,
    )


def _scan_conversations(root: Path) -> list[ConversationSummary]:
    if not root.exists():
        return []
    summaries: list[ConversationSummary] = []
    for entry in root.iterdir():
        if not entry.is_dir() or entry.name == _ARCHIVE_DIRNAME:
            continue
        try:
            summary = _summarize_conversation(entry)
        except Exception:
            logger.exception("Failed to read conversation %s", entry.name)
            continue
        if summary is not None:
            summaries.append(summary)
    summaries.sort(key=lambda s: s.started_at, reverse=True)
    return summaries


class ConversationFiles:
    """Every conversation's files under one root folder.

    Archived conversations live in a reserved ``_archived`` folder under the
    root, which the listing scan skips. Observers registered with
    ``subscribe_conversation_changes`` hear about every change to a listed chat.
    """

    def __init__(
        self,
        root: Path,
        *,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
    ) -> None:
        self.root = Path(root)
        self._clock = clock
        self._new_id = new_id
        self._observers: list[Callable[[ConversationChange], None]] = []

    def conversation_dir(self, conversation_id: str) -> Path:
        """The folder that holds one active conversation's files."""
        return self.root / conversation_id

    def _archived_dir(self) -> Path:
        return self.root / _ARCHIVE_DIRNAME

    def _archived_conv_dir(self, conversation_id: str) -> Path:
        return self._archived_dir() / conversation_id

    def _metadata_path(self, conversation_id: str) -> Path:
        return self.conversation_dir(conversation_id) / "metadata.json"

    def _update_metadata(self, conversation_id: str, changes: dict[str, Any]) -> None:
        path = self._metadata_path(conversation_id)
        metadata = _read_json_dict(path)
        metadata.update(changes)
        _write_json_atomic(path, metadata, indent=2)

    # -- Change notification ---------------------------------------------------

    def subscribe_conversation_changes(
        self, observer: Callable[[ConversationChange], None],
    ) -> Callable[[], None]:
        """Observe changes to listed chats and return a subscription cleanup."""
        self._observers.append(observer)
        return lambda: self._observers.remove(observer)

    def _current_change(self, conversation_id: str) -> ConversationChange:
        for conv_dir, archived in (
            (self.conversation_dir(conversation_id), False),
            (self._archived_conv_dir(conversation_id), True),
        ):
            summary = _summarize_conversation(conv_dir)
            if summary is not None:
                return ConversationChange(conversation_id=conversation_id, summary=summary, archived=archived)
        return ConversationChange(conversation_id=conversation_id)

    def notify_conversation_changed(self, conversation_id: str) -> None:
        """Tell observers how a listed chat looks now. Chats nested below the top level are never listed."""
        if not self._observers or self.conversation_dir(conversation_id).parent != self.root:
            return
        try:
            change = self._current_change(conversation_id)
        except Exception:
            logger.exception("Could not read changed conversation %s", conversation_id)
            return
        for observer in tuple(self._observers):
            try:
                observer(change)
            except Exception:
                logger.exception("Conversation change observer failed for %s", conversation_id)

    # -- Metadata --------------------------------------------------------------

    def load_conversation_metadata(self, conversation_id: str) -> dict[str, Any]:
        """Load conversation metadata, or an empty dict when there is none."""
        return _read_json_dict(self._metadata_path(conversation_id))

    def save_loaded_skills(self, conversation_id: str, skills: frozenset[str]) -> None:
        """Persist loaded skill ids to conversation metadata."""
        self._update_metadata(conversation_id, {"loaded_skills": sorted(skills)})

    def load_loaded_skills(self, conversation_id: str) -> set[str]:
        """Load persisted skill ids from conversation metadata."""
        raw = self.load_conversation_metadata(conversation_id).get("loaded_skills", [])
        return set(raw) if isinstance(raw, list) else set()

    def save_conversation_title(self, conversation_id: str, title: str) -> None:
        """Save or update the title for a conversation."""
        self._update_metadata(conversation_id, {"title": title})
        self.notify_conversation_changed(conversation_id)

    def save_conversation_pinned(self, conversation_id: str, pinned: bool) -> None:
        """Save or update the pinned flag for a conversation."""
        self._update_metadata(conversation_id, {"pinned": pinned})
        self.notify_conversation_changed(conversation_id)

    def save_conversation_folder(self, conversation_id: str, folder_id: str | None) -> None:
        """File a conversation into a folder, or remove it from one.

        Filing into a folder also clears the pinned flag: pinned conversations
        live in their own section, so a folder and a pin are mutually exclusive.
        """
        changes: dict[str, Any] = {"folder_id": folder_id}
        if folder_id is not None:
            changes["pinned"] = False
        self._update_metadata(conversation_id, changes)
        self.notify_conversation_changed(conversation_id)

    def clear_folder_from_conversations(self, folder_id: str) -> int:
        """Unfile every conversation in ``folder_id`` and return how many were cleared."""
        cleared = 0
        for summary in self.list_conversations():
            if summary.folder_id == folder_id:
                self.save_conversation_folder(summary.conversation_id, None)
                cleared += 1
        return cleared

    def save_conversation_profile(self, conversation_id: str, profile_id: str) -> None:
        """Save the agent profile selected for a conversation."""
        self._update_metadata(conversation_id, {"profile_id": profile_id})

    def load_conversation_profile(self, conversation_id: str) -> str | None:
        """Load the agent profile id saved for a conversation, or None."""
        profile_id = self.load_conversation_metadata(conversation_id).get("profile_id")
        return profile_id if isinstance(profile_id, str) else None

    def save_preview_state(self, conversation_id: str, state: dict[str, Any]) -> None:
        """Persist the user's preview-panel tab state for a conversation."""
        self._update_metadata(conversation_id, {"preview_state": state})

    def load_preview_state(self, conversation_id: str) -> dict[str, Any]:
        """Load the persisted preview-panel state, or an empty dict if none."""
        state = self.load_conversation_metadata(conversation_id).get("preview_state")
        return state if isinstance(state, dict) else {}

    # -- Event log and panel sidecars ------------------------------------------

    def load_events(self, conversation_id: str) -> list[dict[str, Any]]:
        """Read a conversation's events.jsonl, or an empty list if it is missing.

        Malformed lines are skipped with a logged warning so a single corrupted
        record can't break resume.
        """
        path = self.conversation_dir(conversation_id) / "events.jsonl"
        if not path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for i, raw in enumerate(path.read_text(encoding="utf-8").splitlines()):
            if not raw.strip():
                continue
            try:
                rows.append(json.loads(raw))
            except Exception:
                logger.exception(
                    "Skipping malformed events.jsonl line %d in conversation %s",
                    i, conversation_id,
                )
        return rows

    def load_browser_tabs(self, conversation_id: str) -> list[BrowserTabSnapshot]:
        """The saved latest-per-tab browser snapshots, or [] when none exist."""
        path = self.conversation_dir(conversation_id) / _BROWSER_TABS_FILENAME
        if not path.exists():
            return []
        try:
            tabs = json.loads(path.read_text(encoding="utf-8"))
            return list(tabs.values()) if isinstance(tabs, dict) else []
        except Exception:
            logger.exception("Failed to read %s", path)
            return []

    def load_browser_tab_map(self, conversation_id: str) -> dict[str, BrowserTabSnapshot]:
        """The saved tab_id → snapshot map, or {} when none exists."""
        path = self.conversation_dir(conversation_id) / _BROWSER_TABS_FILENAME
        if not path.exists():
            return {}
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}

    def save_browser_tabs(self, conversation_id: str, tabs: dict[str, BrowserTabSnapshot]) -> None:
        """Write the full tab_id → snapshot map atomically."""
        _write_json_atomic(self.conversation_dir(conversation_id) / _BROWSER_TABS_FILENAME, tabs)

    def load_terminal(self, conversation_id: str) -> dict[str, list[TerminalEntry]]:
        """The saved per-agent terminal transcripts, or {} when none exist."""
        path = self.conversation_dir(conversation_id) / _TERMINAL_FILENAME
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            logger.exception("Failed to read %s", path)
            return {}

    def save_terminal(self, conversation_id: str, transcripts: dict[str, list[TerminalEntry]]) -> None:
        """Write the full agent_id → entries map atomically."""
        _write_json_atomic(self.conversation_dir(conversation_id) / _TERMINAL_FILENAME, transcripts)

    # -- Listing, archiving, and deletion --------------------------------------

    def list_conversations(self) -> list[ConversationSummary]:
        """List all active conversations, newest first."""
        return _scan_conversations(self.root)

    def list_archived_conversations(self) -> list[ConversationSummary]:
        """List all archived conversations, newest first."""
        return _scan_conversations(self._archived_dir())

    def conversation_exists(self, conversation_id: str) -> bool:
        """Report whether a conversation has a persisted event log on disk."""
        return (self.conversation_dir(conversation_id) / "events.jsonl").exists()

    def ensure_conversation(self, conversation_id: str, *, title: str, profile_id: str) -> None:
        """Persist an empty conversation before its first agent execution."""
        if self._archived_conv_dir(conversation_id).exists():
            raise ValueError("This conversation is archived. Restore it first.")
        conv_dir = self.conversation_dir(conversation_id)
        conv_dir.mkdir(parents=True, exist_ok=True)
        events_path = conv_dir / "events.jsonl"
        if not events_path.exists():
            events_path.touch()
        if not self.load_conversation_metadata(conversation_id).get("title"):
            self._update_metadata(conversation_id, {"title": title[:50]})
        self.save_conversation_profile(conversation_id, profile_id)
        self.notify_conversation_changed(conversation_id)

    def _prune_empty_parents(self, conv_dir: Path) -> None:
        parent = conv_dir.parent
        while parent != self.root and parent.is_dir():
            try:
                parent.rmdir()
                parent = parent.parent
            except OSError:
                break

    def archive_conversation(self, conversation_id: str) -> bool:
        """Move a conversation intact into the archive. Returns False if it isn't active."""
        conv_dir = self.conversation_dir(conversation_id)
        if not conv_dir.exists():
            return False
        dest = self._archived_conv_dir(conversation_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(conv_dir), str(dest))
        self._prune_empty_parents(conv_dir)
        self.notify_conversation_changed(conversation_id)
        return True

    def unarchive_conversation(self, conversation_id: str) -> bool:
        """Restore an archived conversation. Returns False if it isn't archived."""
        src = self._archived_conv_dir(conversation_id)
        if not src.exists():
            return False
        dest = self.conversation_dir(conversation_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(src), str(dest))
        self._prune_empty_parents(src)
        self.notify_conversation_changed(conversation_id)
        return True

    def delete_conversation(self, conversation_id: str) -> bool:
        """Delete a conversation and all its data, active or archived."""
        for conv_dir in (
            self.conversation_dir(conversation_id),
            self._archived_conv_dir(conversation_id),
        ):
            if conv_dir.exists():
                shutil.rmtree(conv_dir)
                self._prune_empty_parents(conv_dir)
                self.notify_conversation_changed(conversation_id)
                return True
        return False

    # -- Folders ---------------------------------------------------------------

    def _folders_path(self) -> Path:
        return self.root / _FOLDERS_FILENAME

    def _read_folders(self) -> list[dict]:
        path = self._folders_path()
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            logger.exception("Failed to read folders registry")
            return []
        return data if isinstance(data, list) else []

    def _write_folders(self, folders: list[dict]) -> None:
        _write_json_atomic(self._folders_path(), folders, indent=2)

    def list_folders(self) -> list[Folder]:
        """Return all folders, ordered for display by ``order`` then creation."""
        folders = [Folder(**f) for f in self._read_folders() if isinstance(f, dict) and f.get("id")]
        folders.sort(key=lambda f: (f.order, f.created_at))
        return folders

    def folder_exists(self, folder_id: str) -> bool:
        """Report whether a folder with this id is registered."""
        return any(f.get("id") == folder_id for f in self._read_folders())

    def create_folder(self, name: str, icon: str | None = None) -> Folder:
        """Create a folder with the given name and icon, ordered after the others."""
        raw = self._read_folders()
        order = 1 + max((int(f.get("order", 0)) for f in raw), default=0)
        folder = Folder(
            id=self._new_id(),
            name=name.strip()[:_MAX_FOLDER_NAME_LEN],
            icon=icon or _DEFAULT_FOLDER_ICON,
            order=order,
            created_at=self._clock().isoformat(),
        )
        raw.append(folder.model_dump())
        self._write_folders(raw)
        return folder

    def update_folder(
        self,
        folder_id: str,
        *,
        name: str | None = None,
        icon: str | None = None,
        order: int | None = None,
    ) -> Folder | None:
        """Update a folder's name, icon, and/or order. Returns None if missing."""
        raw = self._read_folders()
        updated: Folder | None = None
        for entry in raw:
            if entry.get("id") != folder_id:
                continue
            if name is not None:
                entry["name"] = name.strip()[:_MAX_FOLDER_NAME_LEN]
            if icon is not None:
                entry["icon"] = icon
            if order is not None:
                entry["order"] = order
            updated = Folder(**entry)
            break
        if updated is not None:
            self._write_folders(raw)
        return updated

    def delete_folder(self, folder_id: str) -> bool:
        """Remove a folder definition. Returns False if it didn't exist.

        Conversations filed in it keep their ``folder_id`` until the caller
        clears it.
        """
        raw = self._read_folders()
        remaining = [f for f in raw if f.get("id") != folder_id]
        if len(remaining) == len(raw):
            return False
        self._write_folders(remaining)
        return True


__all__ = ["BrowserTabSnapshot", "ConversationFiles", "TerminalEntry", "is_root_user_message"]
