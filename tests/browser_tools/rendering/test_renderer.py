"""Document-renderer behaviors that browse_page depends on.

These pin down the parts of document rendering most likely to break in a
refactor: shadow-DOM piercing, implicit interactivity, accessible-name
resolution, and viewport clipping vs full_page.
"""

from __future__ import annotations

import pytest


from .._helpers import find_ref


@pytest.mark.parametrize(
    "query",
    [
        "",
        "collision=childNodes",
        "collision=own",
        "layout=hidden",
        "layout=offscreen",
        "layout=shadow",
        "layout=dialog",
    ],
    ids=[
        "named-children",
        "named-child-nodes",
        "own-children",
        "hidden-wrapper",
        "offscreen-wrapper",
        "shadow-root",
        "dialog",
    ],
)
async def test_form_fields_cannot_shadow_dom_traversal(browser_tools, open_tab, servers, query):
    tab = await open_tab(f"{servers.primary}/forms/child-properties.html?{query}")
    rendered = await browser_tools.browse_page(tab=tab)

    assert "document rendering failed" not in rendered
    assert find_ref(rendered, role="textbox", name="Passenger count") is not None
    search = find_ref(rendered, role="button", name="Search flights")
    assert search is not None
    if query in {"", "collision=childNodes", "collision=own"}:
        assert rendered.index("Before field") < rendered.index("Passenger count") < rendered.index("After field")
    assert "Flight search submitted" in await browser_tools.click(search, tab=tab)


async def test_shadow_dom_is_pierced(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/shadow-dom/page.html")
    rendered = await browser_tools.browse_page(tab=tab)

    # Controls live inside a (closed) shadow root; the open-shadow init script
    # The renderer must surface them anyway.
    assert find_ref(rendered, role="button", name="Shadow button") is not None
    assert find_ref(rendered, role="textbox", name="Shadow field") is not None


async def test_stale_shadow_refs_are_removed_before_renumbering(browser_tools, open_tab, servers):
    """A newly assigned shadow ref must not collide with a stale hidden one."""
    tab = await open_tab(f"{servers.primary}/shadow-ref-cleanup/page.html")
    first_rendered = await browser_tools.browse_page(full_page=True, tab=tab)
    assert find_ref(first_rendered, role="button", name="First action") is not None
    switch_ref = find_ref(first_rendered, role="button", name="Switch actions")
    assert switch_ref is not None

    second_rendered = await browser_tools.click(switch_ref, tab=tab)
    assert find_ref(second_rendered, role="button", name="First action") is None
    current_ref = find_ref(second_rendered, role="button", name="Second action")
    assert current_ref is not None

    result = await browser_tools.click(current_ref, tab=tab)
    assert "Second action clicked" in result


async def test_implicit_interactivity(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/clickable-divs/page.html")
    rendered = await browser_tools.browse_page(tab=tab)

    # cursor:pointer and tabindex divs are promoted to clickable buttons...
    assert find_ref(rendered, role="button", name="Clickable div") is not None
    assert find_ref(rendered, role="button", name="Focusable div") is not None
    # ...a plain span is not.
    assert find_ref(rendered, role="button", name="Plain text") is None


async def test_accessible_name_resolution(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/accessible-names/page.html")
    rendered = await browser_tools.browse_page(tab=tab)

    assert find_ref(rendered, role="button", name="Aria labelled button") is not None
    assert find_ref(rendered, role="button", name="Labelledby text") is not None
    assert find_ref(rendered, role="textbox", name="For-attr label") is not None
    assert find_ref(rendered, role="textbox", name="Wrapping label") is not None
    assert find_ref(rendered, role="textbox", name="Placeholder name") is not None


@pytest.mark.xfail(
    strict=True,
    reason="aria-labelledby accepts multiple IDs, but the renderer resolves the raw value as one ID",
)
async def test_accessible_name_resolution_supports_multiple_labelledby_ids(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/accessible-names/page.html")
    rendered = await browser_tools.browse_page(tab=tab)

    assert find_ref(rendered, role="textbox", name="Billing address") is not None


@pytest.mark.xfail(
    strict=True,
    reason="promoted elements retain the renderer-injected aria-label after their text changes",
)
async def test_promoted_element_name_updates_after_click(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/label-toggle/page.html")
    rendered = await browser_tools.browse_page(tab=tab)
    ref = find_ref(rendered, role="button", name="Add to cart")
    assert ref is not None

    await browser_tools.click(ref, tab=tab)
    rerendered = await browser_tools.browse_page(tab=tab)

    assert find_ref(rerendered, role="button", name="Remove from cart") is not None


async def test_full_page_reveals_offscreen(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/tall-page/page.html")

    # 4000px down — clipped out of the default viewport rendering...
    default = await browser_tools.browse_page(tab=tab)
    assert find_ref(default, role="button", name="Bottom button") is None
    # ...but present with full_page=True.
    full = await browser_tools.browse_page(full_page=True, tab=tab)
    assert find_ref(full, role="button", name="Bottom button") is not None
