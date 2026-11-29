"""Explicit role attributes on form elements.

An <input>/<textarea>/<select> is always interactive, so an invalid explicit
role (e.g. role="form" on an <input>) must not hide it — the walker falls back
to the implicit role. A valid interactive explicit role is still honored.
"""

from __future__ import annotations


from .._helpers import find_ref


async def test_invalid_explicit_role_falls_back_to_implicit(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/explicit-role/page.html")
    view = await browser_tools.browse_page(tab=tab)

    # role="form" is invalid on an <input>; it must still be a textbox...
    ref = find_ref(view, role="textbox", name="Main search form")
    assert ref is not None
    # ...and fillable.
    result = await browser_tools.fill_field(ref, "hello", tab=tab)
    assert "Main search form = hello" in result


async def test_valid_explicit_role_preserved(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/explicit-role/page.html")
    view = await browser_tools.browse_page(tab=tab)

    # A valid interactive role on an input is kept, not overwritten.
    assert find_ref(view, role="searchbox", name="Valid search") is not None
