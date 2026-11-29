"""Internal browser-domain implementation."""

from ._browser import ActionResult, Browser
from ._document import Document, ResolvedElement
from ._exceptions import BrowserToolError
from ._host import BrowserHost
from ._input import ScrollOutcome
from ._rendering import RenderedDocument
from ._tab import Tab

__all__ = [
    "ActionResult",
    "Browser",
    "BrowserHost",
    "BrowserToolError",
    "Document",
    "RenderedDocument",
    "ResolvedElement",
    "ScrollOutcome",
    "Tab",
]
