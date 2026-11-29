"""Virtual computer file system public API.

This module re-exports the public interfaces for file system operations, data
models, and patch application utilities so that callers can simply import from
``tools._virtual_computer``.  The legacy ``file_system`` facade module is being
removed; update imports accordingly:

    from tools._virtual_computer import write_file, list_dir

Tests may still import internal modules directly if they need to patch
internals, but production code should rely on these exports.
"""

from ._computer import VirtualComputer
from ._edit_ops import insert_text, replace_in_file
from ._file_ops import (
    append_to_file,
    copy_path,
    list_dir,
    make_dirs,
    move_path,
    path_exists,
    prepend_to_file,
    remove_path,
    write_file,
    write_files,
)
from ._install_packages import install_packages
from ._models import (
    ApplyPatchResult,
    DirectoryReadResult,
    DirEntry,
    FileReadResult,
    GrepMatch,
    GrepResult,
    InsertTextResult,
    MakeDirsResult,
    MoveCopyResult,
    PathExistsResult,
    ReadFileError,
    ReadResult,
    ReadTextResult,
    RemovePathResult,
    ReplaceInFileResult,
    TextPatch,
    WriteFileResult,
)
from ._patching import apply_text_patch, apply_unified_diff
from ._read_ops import head, read_file, tail
from ._run_bash_cmd import BashCmdResult, RunBashCmdError
from ._search_ops import grep
from ._stat_ops import exists, is_dir, is_file
from ._receive_file import receive_attachment

__all__ = [
    "ApplyPatchResult",
    "BashCmdResult",
    "DirEntry",
    "DirectoryReadResult",
    "FileReadResult",
    "GrepMatch",
    "GrepResult",
    "InsertTextResult",
    "MakeDirsResult",
    "MoveCopyResult",
    "PathExistsResult",
    "ReadFileError",
    "ReadResult",
    "ReadTextResult",
    "RemovePathResult",
    "RunBashCmdError",
    "ReplaceInFileResult",
    "TextPatch",
    "VirtualComputer",
    "WriteFileResult",
    "append_to_file",
    "apply_text_patch",
    "apply_unified_diff",
    "copy_path",
    "exists",
    "grep",
    "head",
    "insert_text",
    "install_packages",
    "is_dir",
    "is_file",
    "list_dir",
    "make_dirs",
    "move_path",
    "path_exists",
    "prepend_to_file",
    "read_file",
    "receive_attachment",
    "remove_path",
    "replace_in_file",
    "tail",
    "write_file",
    "write_files",
]
