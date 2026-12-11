"""Artifacts index — a persistent catalog of files agents emit (file_output events)."""

from ._index_writer import ArtifactsIndexWriter
from ._models import ArtifactEntry, ArtifactView
from ._store import ArtifactStore

__all__ = [
    "ArtifactEntry",
    "ArtifactStore",
    "ArtifactView",
    "ArtifactsIndexWriter",
]
