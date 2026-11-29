"""Desktop tools for controlling a full GUI desktop environment."""

from ._desktop import Desktop
from ._exec import DesktopExecError

__all__ = ["Desktop", "DesktopExecError"]
