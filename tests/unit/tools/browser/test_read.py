"""Tests for the read_page tool: chunking, search, and page header."""

from __future__ import annotations

import pytest

from browser import BrowserToolError

_BUDGET = 20_000


def _html(*paragraphs: str) -> str:
    return "<body>" + "".join(f"<p>{text}</p>" for text in paragraphs) + "</body>"


@pytest.fixture
def article(fake_browser):
    tab = fake_browser.add_tab(url="https://example.test/article", title="My Article")

    def _load(html: str):
        tab.document_double.html = html
        return tab

    return _load


def _chunk_body(output: str) -> str:
    return output.split("\n\n", 2)[2]


async def _search(browser_tools, article, *paragraphs: str, query: str) -> str:
    article(_html(*paragraphs))
    return await browser_tools.read_page(query=query, tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_returns_markdown(browser_tools, article) -> None:
    article("<body><h1>Title</h1><p>Some content here.</p></body>")

    result = await browser_tools.read_page(tab="1")

    assert "My Article" in result
    assert "https://example.test/article" in result
    assert "Title" in result
    assert "Some content here" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_returns_whole_body_not_just_the_article(browser_tools, article) -> None:
    article(
        "<body><article><h1>Just the headline</h1></article>"
        "<main><p>The real content of the page lives here.</p></main></body>"
    )

    result = await browser_tools.read_page(tab="1")

    assert "Just the headline" in result
    assert "The real content of the page lives here." in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_single_chunk_reports_one_of_one(browser_tools, article) -> None:
    article(_html("Short"))

    result = await browser_tools.read_page(tab="1")

    assert "[chunk 1/1 · 5 chars total]" in result
    assert "Read on with chunk=" not in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_long_content_is_chunked(browser_tools, article) -> None:
    article(_html("word " * 10000))

    result = await browser_tools.read_page(tab="1")

    assert "[chunk 1/3" in result
    assert "Read on with chunk=2" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_chunks_tile_the_page_and_end_on_line_breaks(browser_tools, article) -> None:
    paragraphs = [f"Paragraph number {i} with unique content." for i in range(2000)]
    article(_html(*paragraphs))

    first = await browser_tools.read_page(chunk=1, tab="1")
    total = int(first.split("[chunk 1/", 1)[1].split(" ", 1)[0])
    bodies = [_chunk_body(await browser_tools.read_page(chunk=n, tab="1")) for n in range(1, total + 1)]

    assert total > 1
    assert "\n\n".join(paragraphs) == "".join(bodies)
    for body in bodies[:-1]:
        assert len(body) <= _BUDGET
        assert body.endswith("\n")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_a_line_longer_than_a_chunk_is_hard_split(browser_tools, article) -> None:
    article(_html("x" * (2 * _BUDGET + 5)))

    bodies = [_chunk_body(await browser_tools.read_page(chunk=n, tab="1")) for n in (1, 2, 3)]

    assert [len(body) for body in bodies] == [_BUDGET, _BUDGET, 5]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_chunk_past_end_raises(browser_tools, article) -> None:
    article(_html("Short"))

    with pytest.raises(BrowserToolError, match="past the end"):
        await browser_tools.read_page(chunk=99, tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_chunk_zero_raises(browser_tools) -> None:
    with pytest.raises(BrowserToolError, match="chunk must be 1"):
        await browser_tools.read_page(chunk=0, tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_without_a_page_raises(browser_tools, fake_browser) -> None:
    fake_browser.add_tab(url="about:blank")

    with pytest.raises(BrowserToolError, match="Navigate to a page first"):
        await browser_tools.read_page(tab="1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_header_is_clean(browser_tools, article) -> None:
    """The header is one line: page, url, tab. No viewport, no empty status."""
    article(_html("Content"))

    result = await browser_tools.read_page(tab="1")

    first_line = result.splitlines()[0]
    assert first_line.startswith("[Page: ")
    assert first_line.endswith("| tab=1]")
    assert "Viewport:" not in result
    assert " |  |" not in first_line


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_no_matches(browser_tools, article) -> None:
    result = await _search(browser_tools, article, "Hello world", query="nonexistent")

    assert "no matches on this page" in result
    assert "1 chunks" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_returns_match_with_one_paragraph_of_context(browser_tools, article) -> None:
    result = await _search(browser_tools, article, "alpha", "beta", "gamma", "delta", "epsilon", query="gamma")

    assert "beta\n\ngamma\n\ndelta" in result
    assert "alpha" not in result
    assert "epsilon" not in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_is_case_insensitive(browser_tools, article) -> None:
    result = await _search(browser_tools, article, "Hello World", "foo", "bye", query="hello")

    assert "Hello World" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_matches_all_words_in_any_order(browser_tools, article) -> None:
    result = await _search(
        browser_tools,
        article,
        "HTTP/2 extended persistent connections by multiplexing requests.",
        "An unrelated line about caching.",
        query="multiplexing HTTP/2",
    )

    assert "1 match(es)" in result
    assert "HTTP/2 extended persistent connections" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_requires_every_word_present(browser_tools, article) -> None:
    result = await _search(
        browser_tools,
        article,
        "This line has multiplexing but not the protocol name.",
        "This line has neither term of interest.",
        query="multiplexing HTTP/2",
    )

    assert "no matches on this page" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_separates_distant_passages(browser_tools, article) -> None:
    result = await _search(browser_tools, article, "match one", "a", "b", "c", "d", "match two", query="match")

    assert "match one" in result
    assert "match two" in result
    assert "\n---\n" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_merges_adjacent_matches(browser_tools, article) -> None:
    result = await _search(browser_tools, article, "alpha", "match A", "match B", "omega", query="match")

    assert "match A" in result
    assert "match B" in result
    assert "\n---\n" not in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_header_reports_count_and_chunks(browser_tools, article) -> None:
    result = await _search(browser_tools, article, "match first", "a", "b", "c", "d", "e", "match second", query="match")

    assert '[Search "match" — 2 match(es) in chunk 1 of 1.]' in result
    assert result.count("(chunk 1)") == 2
    assert "Read a chunk to see any of these matches in full." in result
    assert "Narrow the query" not in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_finds_and_labels_matches_beyond_the_first_chunk(browser_tools, article) -> None:
    filler = [f"Filler paragraph {i} " + "x" * 200 for i in range(200)]
    result = await _search(browser_tools, article, "needle a", *filler, "needle b", query="needle")

    assert "(chunk 1)" in result
    assert "(chunk 3)" in result
    assert "in chunks 1 and 3 of 3." in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_ignores_chunk_argument(browser_tools, article) -> None:
    article(_html(*[f"Filler paragraph {i} " + "x" * 200 for i in range(200)], "The secret token."))

    from_first = await browser_tools.read_page(chunk=1, query="secret token", tab="1")
    from_third = await browser_tools.read_page(chunk=3, query="secret token", tab="1")

    assert from_first == from_third
    assert "The secret token." in from_first


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_caps_passage_count_and_says_so(browser_tools, article) -> None:
    paragraphs: list[str] = []
    for i in range(30):
        paragraphs.extend([f"match {i}", "a", "b", "c", "d"])

    result = await _search(browser_tools, article, *paragraphs, query="match")

    assert "30 match(es)" in result
    assert "Showing the first 20." in result
    assert "Narrow the query" in result
    assert result.count("\n---\n") == 19


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_respects_the_read_budget(browser_tools, article) -> None:
    paragraphs: list[str] = []
    for i in range(15):
        paragraphs.extend([f"match {i} " + "x" * 2000, "a", "b", "c", "d"])

    result = await _search(browser_tools, article, *paragraphs, query="match")

    assert "Showing the first" in result
    assert len(result) < _BUDGET + 3000


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_page_does_not_carry_abbreviations_into_the_next_page(browser_tools, article) -> None:
    article('<body><p><abbr title="First definition">API</abbr></p></body>')
    assert "First definition" in await browser_tools.read_page(tab="1")
    article("<body><p>Unrelated page</p></body>")
    assert "First definition" not in await browser_tools.read_page(tab="1")
