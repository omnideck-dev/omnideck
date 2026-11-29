"""Browser domain models and profile persistence.

Runtime and Chromium-heavy APIs live in explicit public modules so importing
profile models during migrations has no execution-side effects.
"""

from browser._profile_store import (
    EMPTY_BROWSER_PROFILE_ID,
    BrowserProfileStore,
    summarize_browser_sites,
)
from browser._profiles import BrowserProfile, BrowserProfileSite
from ._core import ActionResult, Browser, BrowserHost, BrowserToolError, Document, RenderedDocument, ResolvedElement, ScrollOutcome, Tab
from ._runtime import BrowserRuntime
from ._session_pool import BrowserSessionPool

__all__ = [
    "ActionResult",
    "Browser",
    "BrowserHost",
    "BrowserProfile",
    "BrowserProfileSite",
    "BrowserProfileStore",
    "BrowserRuntime",
    "BrowserSessionPool",
    "BrowserToolError",
    "Document",
    "EMPTY_BROWSER_PROFILE_ID",
    "RenderedDocument",
    "ResolvedElement",
    "ScrollOutcome",
    "Tab",
    "summarize_browser_sites",
]
