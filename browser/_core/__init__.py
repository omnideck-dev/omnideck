"""Internal browser-domain implementation."""

from ._browser import ActionResult, Browser
from ._document import Document, ResolvedElement
from ._downloads import format_download_message
from ._exceptions import BrowserToolError
from ._formatting import format_javascript_result, format_page_header, format_rendered_document, format_save_result
from ._host import BrowserHost, start_browser
from ._input import ScrollOutcome
from ._markdown import html_to_markdown
from ._rendering import RenderedDocument
from ._tab import Tab

__all__ = [
    "start_browser",
    "ActionResult",
    "Browser",
    "BrowserHost",
    "BrowserToolError",
    "Document",
    "RenderedDocument",
    "ResolvedElement",
    "ScrollOutcome",
    "Tab",
    "format_download_message",
    "format_javascript_result",
    "format_page_header",
    "format_rendered_document",
    "format_save_result",
    "html_to_markdown",
]
