"""The virtual computer's tools: files, search, patches, shell and attachments."""

from ._computer import VirtualComputer
from ._edit_ops import replace_in_file
from ._file_ops import list_dir, write_file
from ._install_packages import install_packages
from ._patching import apply_text_patch
from ._read_ops import read_file
from ._receive_file import receive_attachment
from ._search_ops import grep

__all__ = [
    "VirtualComputer",
    "apply_text_patch",
    "grep",
    "install_packages",
    "list_dir",
    "read_file",
    "receive_attachment",
    "replace_in_file",
    "write_file",
]
