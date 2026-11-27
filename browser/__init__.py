"""Browser domain models and profile persistence.

Runtime and Chromium-heavy APIs live in explicit public modules so importing
profile models during migrations has no execution-side effects.
"""

from browser._profile_store import (
    DEFAULT_BROWSER_PROFILE_ID,
    EMPTY_BROWSER_PROFILE_ID,
    BrowserProfileStore,
    summarize_browser_sites,
)
from browser._profiles import BrowserProfile, BrowserProfileSite
from ._core import ActionResult, Browser, BrowserHost, BrowserToolError, Document, RenderedDocument, ResolvedElement, ScrollOutcome, Tab, format_download_message, format_javascript_result, format_page_header, format_rendered_document, format_save_result, html_to_markdown, start_browser
from ._runtime import BrowserRuntime, get_browser
from ._session_pool import BrowserSessionPool
from ._events import BrowserScreenshotPayload

__all__ = [
    "start_browser",
    "ActionResult",
    "Browser",
    "BrowserHost",
    "BrowserProfile",
    "BrowserProfileSite",
    "BrowserProfileStore",
    "BrowserRuntime",
    "BrowserScreenshotPayload",
    "BrowserSessionPool",
    "BrowserToolError",
    "DEFAULT_BROWSER_PROFILE_ID",
    "Document",
    "EMPTY_BROWSER_PROFILE_ID",
    "RenderedDocument",
    "ResolvedElement",
    "ScrollOutcome",
    "Tab",
    "format_download_message",
    "format_javascript_result",
    "format_page_header",
    "format_rendered_document",
    "format_save_result",
    "get_browser",
    "html_to_markdown",
    "summarize_browser_sites",
]
