"""High-level file system operations: write a file and list a directory."""

from __future__ import annotations

import base64
import logging
from pathlib import Path

from ._fs_internal import is_binary_file
from ._models import (
    DirectoryReadResult,
    DirEntry,
    FileReadResult,
    ReadFileError,
    ReadResult,
    WriteFileResult,
)

logger = logging.getLogger(__name__)


def write_file(path: str, content: str) -> WriteFileResult:
    """Write UTF-8 text to a file, creating parent directories as needed.

    Args:
        path: File path (relative or absolute).
        content: Text to write.

    Returns:
        WriteFileResult: Success flag and ``file_path``.
    """
    try:
        file_path = Path(path)
        if file_path.parent and not file_path.parent.exists():
            file_path.parent.mkdir(parents=True, exist_ok=True)
        with file_path.open("w", encoding="utf-8") as f:
            f.write(content)
    except Exception as exc:
        logger.exception("Failed to write file at path %s", path)
        return WriteFileResult(success=False, file_path=path, error=str(exc))
    logger.debug("Wrote file at path %s", path)
    return WriteFileResult(success=True, file_path=path)


def _read_file_directory(path: str) -> ReadResult:
    """Read a file (text or base64) or list a directory."""
    try:
        target_path = Path(path)
        if not target_path.exists():
            msg = "Path does not exist: %s" % path
            logger.error(msg)
            raise ReadFileError(msg)
        if target_path.is_file():
            if is_binary_file(target_path):
                with target_path.open("rb") as f:
                    content_bytes = f.read()
                content = base64.b64encode(content_bytes).decode("ascii")
                return FileReadResult(name=path, content=content, encoding="base64")
            with target_path.open("r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            return FileReadResult(name=path, content=content, encoding="utf-8")
        if target_path.is_dir():
            entries: list[DirEntry] = [
                DirEntry(name=entry.name, is_file=entry.is_file(), is_dir=entry.is_dir())
                for entry in target_path.iterdir()
            ]
            return DirectoryReadResult(name=path, entries=entries)
        msg = "Path is neither file nor directory: %s" % path
        logger.error(msg)
        raise ReadFileError(msg)
    except ReadFileError:
        raise
    except OSError as exc:
        logger.exception("Failed to read file or directory at path %s", path)
        msg = "Failed to read file or directory."
        raise ReadFileError(msg) from exc


def list_dir(path: str, *, include_hidden: bool = False) -> DirectoryReadResult:
    """List directory contents.

    Args:
        path: Directory path (relative or absolute).
        include_hidden: Include entries starting with ``.``.

    Returns:
        DirectoryReadResult: Entries with ``name``, ``is_file``, ``is_dir``.
    """
    result = _read_file_directory(path)

    if not isinstance(result, DirectoryReadResult):
        msg = "Path is not a directory: %s" % result.name
        logger.error(msg)
        raise ReadFileError(msg)

    if include_hidden:
        return result

    filtered_entries = [entry for entry in result.entries if not entry.name.startswith(".")]

    return DirectoryReadResult(name=result.name, entries=filtered_entries)
