"""Persistent index of files agents emit as file_output events.

Sources today: the send_file tool (home-dir enforced) and the image/music
generation tools (home-dir by convention).


The index lives in the state folder, outside the per-conversation directories,
so artifacts survive deletion of their source conversation. It is the only
record that a file was ever an artifact (artifact-ness can't be recovered from
disk), so reconcile-on-read never deletes — it overlays a present/missing
status and leaves removal to explicit user actions (delete / prune).

Writes are a read-modify-write of one JSON file with an atomic temp-file +
rename. The index writer is a synchronous event observer, so the event loop
serializes writes and no locking is needed.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from pathlib import Path

from ._models import ArtifactEntry, ArtifactsIndex, ArtifactView

logger = logging.getLogger(__name__)


def _make_id(conversation_id: str, path: str) -> str:
    digest = hashlib.sha256(f"{conversation_id}\x00{path}".encode("utf-8")).hexdigest()
    return digest[:16]


class ArtifactStore:
    """The artifacts index file plus the folder the indexed files live in.

    Ids are keyed by conversation and path, so re-sending the same path updates
    the one entry instead of creating duplicates.
    """

    def __init__(self, index_dir: Path, files_root: Path) -> None:
        self._index_path = Path(index_dir) / "index.json"
        self.files_root = Path(files_root)

    def _resolve_under_home(self, path: str) -> Path | None:
        home = self.files_root.resolve()
        resolved = (home / path).resolve()
        if not resolved.is_relative_to(home):
            return None
        return resolved

    def _file_exists(self, path: str) -> bool:
        resolved = self._resolve_under_home(path)
        return bool(resolved and resolved.is_file())

    def _load_index(self) -> ArtifactsIndex:
        if not self._index_path.exists():
            return ArtifactsIndex()
        try:
            return ArtifactsIndex.model_validate_json(self._index_path.read_text(encoding="utf-8"))
        except Exception:
            logger.exception("Artifacts index unreadable at %s; starting empty", self._index_path)
            return ArtifactsIndex()

    def _save_index(self, index: ArtifactsIndex) -> None:
        self._index_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._index_path.with_suffix(".tmp")
        tmp.write_text(index.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(self._index_path)

    def count(self) -> int:
        """How many artifacts the index holds."""
        return len(self._load_index().artifacts)

    def record(
        self,
        *,
        conversation_id: str,
        path: str,
        filename: str,
        content_type: str,
        agent_name: str | None,
        sent_at: str,
    ) -> ArtifactEntry:
        """Upsert an artifact by (conversation_id, path).

        ``sent_at`` is when this send happened. First sight sets created_at to
        it; every send sets updated_at to it and refreshes the display fields.
        """
        index = self._load_index()
        artifact_id = _make_id(conversation_id, path)
        existing = index.artifacts.get(artifact_id)
        entry = ArtifactEntry(
            id=artifact_id,
            conversation_id=conversation_id,
            path=path,
            filename=filename,
            content_type=content_type,
            agent_name=agent_name,
            created_at=existing.created_at if existing else sent_at,
            updated_at=sent_at,
        )
        index.artifacts[artifact_id] = entry
        self._save_index(index)
        return entry

    def get(self, artifact_id: str) -> ArtifactEntry | None:
        """Return one indexed artifact by its stable id."""
        return self._load_index().artifacts.get(artifact_id)

    def reconcile(self, entries: Iterable[ArtifactEntry]) -> list[ArtifactView]:
        """Overlay live on-disk status onto entries without changing the index."""
        return [
            ArtifactView(
                **entry.model_dump(),
                status="present" if self._file_exists(entry.path) else "missing",
            )
            for entry in entries
        ]

    def delete(self, artifact_id: str, *, delete_file: bool = False) -> bool:
        """Remove one artifact from the index and optionally unlink its file.

        Returns True if an entry was removed. File deletion only reaches files
        inside the files folder and ignores a file that is already gone.
        """
        index = self._load_index()
        entry = index.artifacts.pop(artifact_id, None)
        if entry is None:
            return False
        if delete_file:
            resolved = self._resolve_under_home(entry.path)
            if resolved and resolved.is_file():
                try:
                    resolved.unlink()
                except OSError:
                    logger.exception("Failed to delete artifact file %s", resolved)
        self._save_index(index)
        return True

    def prune_missing(self, conversation_id: str | None = None) -> int:
        """Remove entries whose file is gone from disk. Returns the count removed."""
        index = self._load_index()
        stale = [
            aid
            for aid, entry in index.artifacts.items()
            if (conversation_id is None or entry.conversation_id == conversation_id)
            and not self._file_exists(entry.path)
        ]
        for aid in stale:
            del index.artifacts[aid]
        if stale:
            self._save_index(index)
        return len(stale)

    def list(self, conversation_id: str | None = None) -> list[ArtifactEntry]:
        """List indexed artifacts, optionally one conversation's, newest first."""
        entries = list(self._load_index().artifacts.values())
        if conversation_id is not None:
            entries = [e for e in entries if e.conversation_id == conversation_id]
        entries.sort(key=lambda e: e.updated_at, reverse=True)
        return entries


__all__ = ["ArtifactStore"]
