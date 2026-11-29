"""read_page returns the whole page as markdown, navigable by chunk and query."""

from __future__ import annotations

import json

import pytest

from browser import BrowserToolError

from .._helpers import LONG_ARTICLE_MATCH_SECTION, LONG_ARTICLE_SECTIONS

_EXPECTED_MARKDOWN = """\
# The Hubble Telescope

Hubble has orbited Earth since 1990, returning deep-field images of distant galaxies.

## Instruments

It carries cameras and spectrographs. See the [mission overview](</article/article.html>) for details.

  * Wide Field Camera 3
  * Cosmic Origins Spectrograph"""


async def _evaluate(browser_tools, code: str, tab: str):
    """Run JavaScript through the public tool and return its decoded result."""
    output = await browser_tools.execute_javascript(code, tab=tab)
    assert output.startswith("[JavaScript: success]\nResult: ")
    return json.loads(output.split("Result: ", maxsplit=1)[1].split("\n", maxsplit=1)[0])


def _split(text: str) -> tuple[str, str, str]:
    """Split a read_page result into (header block, status line(s), markdown)."""
    header, _, rest = text.partition("\n\n")
    status, _, body = rest.partition("\n\n")
    return header, status, body


async def test_read_page_returns_markdown(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/article/article.html")
    text = await browser_tools.read_page(tab=tab)

    # Output is "[Page: ...]\n\n[chunk ...]\n\n<markdown>". The header's URL port
    # is runtime-dependent; the rest is exact.
    header, status, body = _split(text)
    assert f"[Page: The Hubble Telescope | {servers.primary}/article/article.html" in header
    # No viewport line and no empty status slot on a read.
    assert "Viewport:" not in text
    assert header.endswith("]")
    assert " |  |" not in header
    # A page that fits in one chunk says so and offers no next chunk.
    assert status == f"[chunk 1/1 · {len(_EXPECTED_MARKDOWN):,} chars total]"
    assert body == _EXPECTED_MARKDOWN


async def test_read_page_returns_whole_page_not_the_article(browser_tools, open_tab, servers):
    # Regression for pages like noaa.gov: an <article> wraps only the lead
    # headline, sitting beside the <main> that holds the real content. Reading
    # the whole page returns both, so no selector can strand the agent on the
    # headline alone.
    tab = await open_tab(f"{servers.primary}/thin-article/thin-article.html")
    _, _, body = _split(await browser_tools.read_page(tab=tab))

    assert "Storm warning issued for the eastern seaboard" in body
    assert "Latest forecasts" in body
    assert "tropical storm forecasts" in body
    assert "Northeast River Forecast Center" in body
    assert "Contact the newsroom" in body


async def test_read_page_returns_all_reviews_not_the_first(browser_tools, open_tab, servers):
    # Regression for pages like letterboxd.com: the first <article> wraps a
    # single review nested inside a large <main>. Reading the whole page returns
    # the synopsis, the credits, and every review, each exactly once.
    tab = await open_tab(f"{servers.primary}/thin-article/nested-review.html")
    _, _, body = _split(await browser_tools.read_page(tab=tab))

    assert "Thirty years after the events" in body
    assert "Directed by Denis Villeneuve" in body
    assert "Review by neon_dreams" in body
    assert "Review by late_night_screening" in body
    assert body.count("Review by cinephile_42") == 1


async def _read_all_chunks(browser_tools, tab: str) -> list[tuple[str, str]]:
    """Read every chunk in order and return each one's (status, body)."""
    chunks: list[tuple[str, str]] = []
    for chunk in range(1, 50):
        _, status, body = _split(await browser_tools.read_page(chunk=chunk, tab=tab))
        chunks.append((status, body))
        if f"Read on with chunk={chunk + 1}" not in status:
            return chunks
    pytest.fail("The page did not finish within the expected chunks")


async def test_read_page_chunks_reassemble(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/long-article")
    chunks = await _read_all_chunks(browser_tools, tab)

    # The content spans more than one chunk, and every chunk says where it sits.
    assert len(chunks) > 1
    for number, (status, _body) in enumerate(chunks, start=1):
        assert status.startswith(f"[chunk {number}/{len(chunks)} ·")

    # The chunks reconstruct the whole page in order with no overlap or gap.
    whole = "".join(body for _status, body in chunks)
    headings = [f"## Section {number}" for number in range(1, LONG_ARTICLE_SECTIONS + 1)]
    assert all(whole.count(heading + "\n") == 1 for heading in headings)
    positions = [whole.index(heading + "\n") for heading in headings]
    assert positions == sorted(positions)

    # Reading past the last chunk is an error, not an empty result.
    with pytest.raises(BrowserToolError, match="past the end"):
        await browser_tools.read_page(chunk=len(chunks) + 1, tab=tab)


async def test_read_page_chunk_boundary_lands_on_a_line(browser_tools, open_tab, servers):
    # A chunk ends at a line break rather than mid-word whenever the line fits
    # the budget, so a paragraph is not sliced in half.
    tab = await open_tab(f"{servers.primary}/long-article")
    chunks = await _read_all_chunks(browser_tools, tab)

    assert chunks[0][1].startswith("# Long log")
    for _status, body in chunks[:-1]:
        assert body.endswith("\n")


async def test_read_page_chunk_zero_raises(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/article/article.html")

    with pytest.raises(BrowserToolError, match="chunk must be 1"):
        await browser_tools.read_page(chunk=0, tab=tab)


async def test_read_page_status_line_signals_more_chunks(browser_tools, open_tab, servers):
    # The "more remains" cue lives on the chunk status line, not a viewport
    # line. A non-final chunk names the next one; the final chunk doesn't.
    tab = await open_tab(f"{servers.primary}/long-article")
    chunks = await _read_all_chunks(browser_tools, tab)
    first_status = chunks[0][0]
    last_status = chunks[-1][0]

    assert "Read on with chunk=2" in first_status
    assert last_status.startswith(f"[chunk {len(chunks)}/{len(chunks)} ·")
    assert "Read on with chunk=" not in last_status


async def test_read_page_query_locates_matches_by_chunk(browser_tools, open_tab, servers):
    # Query searches the whole page, not just one chunk, and tells the agent
    # which chunk the match sits in so it can go read around it.
    tab = await open_tab(f"{servers.primary}/long-article")
    chunks = await _read_all_chunks(browser_tools, tab)
    match_chunk = next(
        number for number, (_status, body) in enumerate(chunks, start=1) if "spectrograph" in body
    )
    assert match_chunk > 1

    _, _, rest = (await browser_tools.read_page(query="spectrograph", tab=tab)).partition("\n\n")

    assert f'[Search "spectrograph" — 1 match(es) in chunk {match_chunk} of {len(chunks)}.]' in rest
    assert rest.rstrip().endswith(f"(chunk {match_chunk})")
    assert "The spectrograph was recalibrated before dawn." in rest
    # A real paragraph of context either side comes along with the match.
    assert f"## Section {LONG_ARTICLE_MATCH_SECTION}" in rest


async def test_read_page_query_context_is_not_a_blank_line(browser_tools, open_tab, servers):
    # Markdown separates blocks with blank lines. Context is counted in
    # non-blank lines, so a match arrives with real surrounding prose rather
    # than the blank separator that follows every block.
    tab = await open_tab(f"{servers.primary}/article/article.html")
    _, _, rest = (await browser_tools.read_page(query="orbited", tab=tab)).partition("\n\n")

    assert "Hubble has orbited Earth" in rest
    assert "# The Hubble Telescope" in rest
    assert "## Instruments" in rest


async def test_read_page_query_no_matches(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/article/article.html")
    text = await browser_tools.read_page(query="quasar", tab=tab)

    assert '[Search "quasar" — no matches on this page' in text
    assert "1 chunks" in text


async def test_read_page_includes_nested_shadow_content_and_distributed_slots(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/shadow-content/page.html")
    _, _, body = _split(await browser_tools.read_page(tab=tab))

    assert "Privacy choices" in body
    assert "# Example Money Market Fund" in body
    assert "## Performance" in body
    assert "Seven-day yield: **3.63%**." in body
    assert "* NAV: $1.00" in body
    assert "[Prospectus](</documents/prospectus.pdf>)" in body
    for text in (
        "An investment profile rendered with web components.",
        "Slotted risk disclosure.",
        "Default disclosure.",
        "Default slot paragraph.",
        "Light DOM footer.",
    ):
        assert body.count(text) == 1
    assert "Unused" not in body
    assert "Unassigned light DOM content" not in body
    assert body.index("Privacy choices") < body.index("# Example") < body.index("## Performance")
    assert body.index("## Performance") < body.index("Default disclosure") < body.index("Light DOM footer")


async def test_shadow_content_can_be_searched(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/shadow-content/page.html")
    search = await browser_tools.read_page(query="Seven-day yield", tab=tab)
    assert "1 match(es)" in search
    assert "3.63%" in search


async def test_shadow_content_read_does_not_mutate_page_or_construct_components(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/shadow-content/page.html")
    snapshot = """({
        html: document.documentElement.outerHTML,
        constructions: window.componentConstructions,
        slots: document.querySelector('fund-overview').shadowRoot.querySelector('slot').assignedNodes().length,
    })"""
    before = await _evaluate(browser_tools, snapshot, tab)
    first = await browser_tools.read_page(tab=tab)
    assert "Seven-day yield" in first
    assert await browser_tools.read_page(tab=tab) == first
    after = await _evaluate(browser_tools, snapshot, tab)
    assert before == after
    assert after["constructions"] == 2


async def test_save_page_content_matches_shadow_dom_read(browser_tools, open_tab, servers, tmp_path):
    tab = await open_tab(f"{servers.primary}/shadow-content/page.html")
    _, _, body = _split(await browser_tools.read_page(tab=tab))
    await browser_tools.save_page_content("profile.md", tab=tab)
    saved = (tmp_path / "profile.md").read_text()
    assert "Seven-day yield" in saved
    assert saved.strip() == body


async def test_read_page_extracts_shadow_content_from_selected_cross_origin_frame(browser_tools, open_tab, servers):
    url = servers.embed(f"{servers.secondary}/shadow-content/page.html")
    tab = await open_tab(url)
    _, _, body = _split(await browser_tools.read_page(tab=tab))
    assert "# Example Money Market Fund" in body
    assert "Seven-day yield" in body
    assert "Host page heading" not in body


async def test_read_page_excludes_inert_templates_but_keeps_instantiated_content(browser_tools, open_tab, servers):
    tab = await open_tab(f"{servers.primary}/template-content/page.html")
    template = "document.querySelector('#article-template').innerHTML"
    before = await _evaluate(browser_tools, template, tab)
    _, _, body = _split(await browser_tools.read_page(tab=tab))

    assert "{{" not in body
    assert body == (
        "# News\n\nPublished news appears here.\n\nInstantiated article.\n\n"
        "Published component content.\n\nNews footer."
    )
    assert await _evaluate(browser_tools, template, tab) == before


async def test_save_page_content_excludes_inert_templates(browser_tools, open_tab, servers, tmp_path):
    tab = await open_tab(f"{servers.primary}/template-content/page.html")
    await browser_tools.save_page_content("news.md", tab=tab)

    saved = (tmp_path / "news.md").read_text()
    assert "{{" not in saved
    assert saved.count("Instantiated article.") == 1
    assert "Published component content." in saved
