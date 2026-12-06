"""LLM-facing Browser tools.

Browser state persists between tool calls within its conversation or agent
scope. Runtime and Chromium lifecycle APIs live in the top-level ``browser``
domain package.

Public API:
- goto: Navigate an existing tab to a URL.
- new_tab: Open a new tab at a URL.
- close_tab: Close a tab; its ID is not reused.
- browse_page: Browse the current page (no navigation) with ``[role] name``
  markers for interactive elements.  Optional ``scope`` parameter to focus
  on a specific section.
- read_page: Read the current page as clean markdown text for reading
  articles, documentation, or search results.
- click, fill_field, press_keys, select_option, scroll_page, go_back, drag:
  Interaction tools that return a formatted rendered-document string.
- inspect_page: Visually inspect the current page and answer a question about it.
- execute_javascript: Execute arbitrary JavaScript for advanced scenarios (use sparingly;
  prefer structured tools like click, fill_field for reliability).
"""

from browser import BrowserToolError

from ._tools import BrowserTools

__all__ = [
    "BrowserTools",
    "BrowserToolError",
]
