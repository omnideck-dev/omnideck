"""press_keys sends key presses to the focused element (e.g. Enter submits)."""

from __future__ import annotations


from .._helpers import find_ref


async def test_press_enter_submits_form(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/forms/enter-submit.html")
    view = await browser_tools.browse_page(tab=tab)

    q = find_ref(view, role="textbox", name="Query")
    assert q is not None
    await browser_tools.fill_field(q, "hello", tab=tab)

    result = await browser_tools.press_keys(["Enter"], tab=tab)
    assert "Submitted: hello" in result
