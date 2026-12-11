"""Text patch application."""

import logging
from pathlib import Path

from ._fs_internal import is_binary_file, write_text_lines
from ._models import ApplyPatchResult

logger = logging.getLogger(__name__)


def apply_text_patch(path: str, old_text: str, new_text: str) -> ApplyPatchResult:
    """Replace a unique block of text in a file with new content.

    The old_text must match exactly one location in the file (character-for-
    character, including whitespace). If it matches zero or multiple locations
    the operation fails with a descriptive error.

    Args:
        path: Target file path.
        old_text: Exact text to find and replace. Must be unique in the file.
        new_text: Replacement text.

    Returns:
        ApplyPatchResult: Success flag, ``file_path``, and unified ``diff``.
    """
    try:
        abs_path = Path(path)
        if not abs_path.exists() or not abs_path.is_file():
            return ApplyPatchResult(success=False, file_path=path, error="File does not exist")
        if is_binary_file(abs_path):
            return ApplyPatchResult(success=False, file_path=path, error="Binary file not supported")

        content = abs_path.read_text(encoding="utf-8", errors="replace")
        count = content.count(old_text)

        if count == 0:
            return ApplyPatchResult(
                success=False,
                file_path=path,
                error="No match found. Ensure old_text matches the file content exactly, "
                "including whitespace and indentation.",
            )
        if count > 1:
            return ApplyPatchResult(
                success=False,
                file_path=path,
                error=f"Found {count} matches. Include more surrounding context "
                "in old_text to make a unique match.",
            )

        if old_text == new_text:
            return ApplyPatchResult(success=True, file_path=path)

        new_content = content.replace(old_text, new_text, 1)
        write_text_lines(abs_path, new_content.splitlines(keepends=True))
        return ApplyPatchResult(success=True, file_path=path)
    except (OSError, ValueError) as exc:  # pragma: no cover
        logger.exception("Failed to apply text patch to %s", path)
        return ApplyPatchResult(success=False, file_path=path, error=str(exc))


