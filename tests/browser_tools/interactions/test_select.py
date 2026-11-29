"""Direct dropdown selection, change events, and navigation outcomes."""

from __future__ import annotations

import pytest


from .._helpers import find_ref


async def test_select_result_uses_current_selection(browser_tools, open_tab, servers):
    """Rendered value follows current selection, not initial selected markup."""
    tab = await open_tab(f"{servers.primary}/forms/select/selected-option.html")
    view = await browser_tools.browse_page(tab=tab)
    fruit = find_ref(view, role="combobox", name="Fruit")
    assert fruit is not None

    result = await browser_tools.select_option(fruit, "Banana", tab=tab)

    assert "Fruit = Banana" in result
    assert "Selected Banana" in result


async def test_long_select_dispatches_change(browser_tools, open_tab, servers):
    """Long dropdown lists select the requested option and notify the page."""
    tab = await open_tab(f"{servers.primary}/forms/select/long-options.html")
    view = await browser_tools.browse_page(tab=tab)
    item = find_ref(view, role="combobox", name="Item")
    assert item is not None

    result = await browser_tools.select_option(item, "Item 35", tab=tab)

    assert "Item = Item 35" in result
    assert "Selected Item 35" in result


@pytest.mark.parametrize("reload", [False, True], ids=["navigation", "same-url-reload"])
@pytest.mark.parametrize("embedded", [False, True], ids=["main-frame", "cross-origin-frame"])
async def test_select_option_succeeds_when_change_navigates(browser_tools, open_tab, servers, reload, embedded):
    url = f"{servers.secondary}/forms/select/navigation.html?reload={str(reload).lower()}"
    if embedded:
        url = servers.embed(url)
    tab = await open_tab(url)
    view = await browser_tools.browse_page(tab=tab)
    location = find_ref(view, role="combobox", name="Location")
    assert location is not None

    result = await browser_tools.select_option(location, "Remote (US)", tab=tab)

    assert "Location = Remote (US)" in result
    assert "Showing remote jobs" in result
    assert "Selection events: input=1, change=1" in result
    assert "Observed selections: remote" in [line.strip() for line in result.splitlines()]


async def test_select_option_does_not_commit_intermediate_options(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/forms/select/history.html")
    location = find_ref(await browser_tools.browse_page(tab=tab), name="Location")
    assert location is not None

    result = await browser_tools.select_option(location, "Remote (US)", tab=tab)

    assert "Location = Remote (US)" in result
    assert "Selected filter: remote" in result
    assert "Observed selections: remote" in [line.strip() for line in result.splitlines()]
