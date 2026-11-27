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

from ._browse import browse_page
from ._interactions import (
    click,
    drag,
    fill_field,
    press_and_hold,
    press_keys,
    scroll_page,
)
from ._navigation import close_tab, go_back, goto, new_tab
from ._read import read_page
from ._save import save_page_content
from ._scripting import execute_javascript
from ._select import select_option
from ._vision import (
    make_inspect_page_tool,
)

__all__ = [
    "BrowserToolError",
    "browse_page",
    "click",
    "close_tab",
    "drag",
    "execute_javascript",
    "fill_field",
    "go_back",
    "goto",
    "make_inspect_page_tool",
    "new_tab",
    "press_and_hold",
    "press_keys",
    "read_page",
    "save_page_content",
    "scroll_page",
    "select_option",
]
