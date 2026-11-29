"""Edit operations for files: replace literal strings.

UTF-8 only, atomic writes.
"""

from __future__ import annotations

import logging
from pathlib import Path

from ._fs_internal import is_binary_file, write_text_lines
from ._models import ReplaceInFileResult

logger = logging.getLogger(__name__)


def replace_in_file(
    path: str,
    pattern: str,
    replacement: str,
) -> ReplaceInFileResult:
    """Replace all occurrences of a literal string in a text file.

    Args:
        path: File path.
        pattern: Literal string to find. All occurrences are replaced.
        replacement: Replacement text.

    Returns:
        ReplaceInFileResult: Success flag, ``file_path``, and count of replacements.
    """
    try:
        abs_path = Path(path)
        if not abs_path.exists() or not abs_path.is_file():
            return ReplaceInFileResult(
                success=False,
                file_path=path,
                replacements=0,
                error="file not found",
            )
        if is_binary_file(abs_path):
            return ReplaceInFileResult(
                success=False,
                file_path=path,
                replacements=0,
                error="binary file not supported",
            )

        text = abs_path.read_text(encoding="utf-8", errors="replace")
        count = text.count(pattern)
        new_text = text.replace(pattern, replacement)

        if count > 0:
            write_text_lines(abs_path, new_text.splitlines(keepends=True))

        return ReplaceInFileResult(
            success=True,
            file_path=path,
            replacements=count,
        )
    except OSError:  # pragma: no cover - defensive
        logger.exception("replace_in_file failed for %s", path)
        return ReplaceInFileResult(
            success=False,
            file_path=path,
            replacements=0,
            error="replace failed",
        )
