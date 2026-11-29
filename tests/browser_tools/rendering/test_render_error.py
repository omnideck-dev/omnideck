"""Rendering failures remain actionable through the public browser tools."""

from __future__ import annotations



async def test_render_error_returns_fallback(browser_tools, open_tab, servers):
    """A DOM evaluation error explains the failure and offers recovery."""
    tab = await open_tab(f"{servers.primary}/snapshot-error/page.html")

    rendered = await browser_tools.browse_page(tab=tab)

    assert "Page content unavailable" in rendered
    assert "document rendering failed" in rendered
    assert "browse_page()" in rendered
    assert "read_page()" in rendered
    assert "Readable fallback content" in await browser_tools.read_page(tab=tab)
