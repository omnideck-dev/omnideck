"""save_page_content writes the current page as markdown to the home dir."""

from __future__ import annotations

import pytest

from browser import BrowserToolError

_EXPECTED_MARKDOWN = """\
# The Hubble Telescope

Hubble has orbited Earth since 1990, returning deep-field images of distant galaxies.

## Instruments

It carries cameras and spectrographs. See the [mission overview](</article/article.html>) for details.

  * Wide Field Camera 3
  * Cosmic Origins Spectrograph"""


async def test_save_page_content_writes_markdown(browser_tools, open_tab, servers, tmp_path):
    home = tmp_path

    tab = await open_tab(f"{servers.primary}/article/article.html")
    result = await browser_tools.save_page_content("article.md", tab=tab)

    saved = home / "article.md"
    assert saved.exists()
    assert saved.read_text().strip() == _EXPECTED_MARKDOWN
    # The tool returns a "[Saved: <name> | <full path> | <size> bytes]" line.
    assert result == f"[Saved: article.md | {saved} | {saved.stat().st_size} bytes]"


async def test_save_page_content_rejects_paths(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/article/article.html")

    with pytest.raises(BrowserToolError):
        await browser_tools.save_page_content("sub/dir/page.md", tab=tab)
