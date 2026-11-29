"""Contract tests for the browser tools exposed to agents."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from tests.unit.tools.browser.support.tools import make_browser_tools

_tools = make_browser_tools(None, Path("unused"))

_TOOL_SIGNATURES = {
    _tools.browse_page: "(scope: 'str | None' = None, full_page: 'bool' = False, *, tab: 'str') -> 'str'",
    _tools.click: "(ref: 'str', *, tab: 'str') -> 'str'",
    _tools.close_tab: "(*, tab: 'str') -> 'str'",
    _tools.drag: "(source: 'str', target: 'str', *, tab: 'str') -> 'str'",
    _tools.execute_javascript: "(code: 'str', timeout_ms: 'int' = 10000, *, tab: 'str') -> 'str'",
    _tools.fill_field: "(ref: 'str', value: 'str | int | float | bool | None', *, tab: 'str') -> 'str'",
    _tools.go_back: "(*, tab: 'str') -> 'str'",
    _tools.goto: "(url: 'str', *, tab: 'str') -> 'str'",
    _tools.inspect_page: "(prompt: 'str', *, mode: 'str' = 'full_page', ref: 'str | None' = None, tab: 'str') -> 'str'",
    _tools.new_tab: "(url: 'str') -> 'str'",
    _tools.press_and_hold: "(ref: 'str', duration_ms: 'int' = 3000, *, tab: 'str') -> 'str'",
    _tools.press_keys: "(keys: 'list[str]', *, tab: 'str') -> 'str'",
    _tools.read_page: "(chunk: 'int' = 1, query: 'str | None' = None, *, tab: 'str') -> 'str'",
    _tools.save_page_content: "(filename: 'str', *, tab: 'str') -> 'str'",
    _tools.scroll_page: "(direction: 'str' = 'down', amount: 'int | None' = None, *, tab: 'str') -> 'str'",
    _tools.select_option: "(ref: 'str', value: 'str', wait_after_select_ms: 'int | None' = None, *, tab: 'str') -> 'str'",
}


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "expected"), _TOOL_SIGNATURES.items())
def test_agent_tool_signature_is_pinned(tool, expected: str) -> None:
    """Pin each intentional agent-tool signature."""
    assert str(inspect.signature(tool, follow_wrapped=True)) == expected


@pytest.mark.unit
@pytest.mark.parametrize("tool", _TOOL_SIGNATURES)
def test_agent_tool_has_google_style_docstring(tool) -> None:
    """Require complete Google-style documentation on every browser tool."""
    docstring = inspect.getdoc(tool)
    assert docstring is not None
    assert "Args:" in docstring
    assert "Returns:" in docstring
    assert "Raises:" in docstring

    parameters = inspect.signature(tool, follow_wrapped=True).parameters
    args_section = docstring.split("Args:", 1)[1].split("Returns:", 1)[0]
    for name in parameters:
        assert f"{name}:" in args_section
