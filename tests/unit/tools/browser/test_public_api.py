"""Contract tests for the browser tools exposed to agents."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from tests.unit.tools.browser.support.tools import make_browser_tools

_TOOL_SIGNATURES = {
    "browse_page": "(scope: 'str | None' = None, full_page: 'bool' = False, *, tab: 'str') -> 'str'",
    "click": "(ref: 'str', *, tab: 'str') -> 'str'",
    "close_tab": "(*, tab: 'str') -> 'str'",
    "drag": "(source: 'str', target: 'str', *, tab: 'str') -> 'str'",
    "execute_javascript": "(code: 'str', timeout_ms: 'int' = 10000, *, tab: 'str') -> 'str'",
    "fill_field": "(ref: 'str', value: 'str | int | float | bool | None', *, tab: 'str') -> 'str'",
    "go_back": "(*, tab: 'str') -> 'str'",
    "goto": "(url: 'str', *, tab: 'str') -> 'str'",
    "inspect_page": "(prompt: 'str', *, mode: 'str' = 'full_page', ref: 'str | None' = None, tab: 'str') -> 'str'",
    "new_tab": "(url: 'str') -> 'str'",
    "press_and_hold": "(ref: 'str', duration_ms: 'int' = 3000, *, tab: 'str') -> 'str'",
    "press_keys": "(keys: 'list[str]', *, tab: 'str') -> 'str'",
    "read_page": "(chunk: 'int' = 1, query: 'str | None' = None, *, tab: 'str') -> 'str'",
    "save_page_content": "(filename: 'str', *, tab: 'str') -> 'str'",
    "scroll_page": "(direction: 'str' = 'down', amount: 'int | None' = None, *, tab: 'str') -> 'str'",
    "select_option": "(ref: 'str', value: 'str', wait_after_select_ms: 'int | None' = None, *, tab: 'str') -> 'str'",
}


@pytest.mark.unit
@pytest.mark.parametrize(("name", "expected"), _TOOL_SIGNATURES.items())
def test_agent_tool_signature_is_pinned(name: str, expected: str, tmp_path: Path) -> None:
    """Pin each intentional agent-tool signature."""
    tool = getattr(make_browser_tools(None, tmp_path), name)
    assert str(inspect.signature(tool, follow_wrapped=True)) == expected


@pytest.mark.unit
@pytest.mark.parametrize("name", _TOOL_SIGNATURES)
def test_agent_tool_has_google_style_docstring(name: str, tmp_path: Path) -> None:
    """Require complete Google-style documentation on every browser tool."""
    tool = getattr(make_browser_tools(None, tmp_path), name)
    docstring = inspect.getdoc(tool)
    assert docstring is not None
    assert "Args:" in docstring
    assert "Returns:" in docstring
    assert "Raises:" in docstring

    parameters = inspect.signature(tool, follow_wrapped=True).parameters
    args_section = docstring.split("Args:", 1)[1].split("Returns:", 1)[0]
    for name in parameters:
        assert f"{name}:" in args_section
