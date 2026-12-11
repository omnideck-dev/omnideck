"""Tests for the fetch_url tool."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from curl_cffi.requests import exceptions as requests_exceptions

from tools import make_fetch_url_tool



def _url() -> str:
    return f"https://example.test/{uuid.uuid4().hex}"


class _FakeResponse:
    def __init__(self, status: int, content_type: str, body: str | bytes) -> None:
        self.status_code = status
        self.headers = {"content-type": content_type}
        self.content = body if isinstance(body, bytes) else body.encode()
        self.text = body if isinstance(body, str) else body.decode(errors="replace")


def _patch_fetch(
    monkeypatch: pytest.MonkeyPatch,
    *,
    status: int = 200,
    content_type: str = "text/html",
    body: str | bytes = "<html><body><p>hello</p></body></html>",
    exc: Exception | None = None,
) -> None:
    """Replace the curl_cffi session so fetch_url runs offline."""

    class _FakeSession:
        async def __aenter__(self) -> _FakeSession:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def get(self, _url: str, **_kwargs: object) -> _FakeResponse:
            if exc is not None:
                raise exc
            return _FakeResponse(status, content_type, body)

    monkeypatch.setattr("curl_cffi.requests.AsyncSession", _FakeSession)


def _patch_extract(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    """Force trafilatura extraction to return a fixed value."""
    monkeypatch.setattr("trafilatura.extract", lambda _html, **_kwargs: value)


def _saved_path(out: str) -> Path:
    match = re.search(r"saved: (\S+?)[\]|\s]", out)
    assert match, out
    return Path(match.group(1))


@pytest.fixture
def fetch_url(tmp_path):
    return make_fetch_url_tool(tmp_path)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_returns_text_and_saves_file(
    fetch_url,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A normal page returns a header + inline text and writes the full file."""
    _patch_fetch(monkeypatch)
    _patch_extract(monkeypatch, "# Heading\n\nBody paragraph.")

    out = await fetch_url(_url())

    assert "HTTP 200" in out
    assert "Heading" in out
    assert "Body paragraph." in out
    assert "truncated" not in out
    assert "Heading" in _saved_path(out).read_text()
    assert _saved_path(out).parent == tmp_path


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_truncates_long_page(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A long page is truncated inline but saved in full to the file."""
    full = "x" * 50_000
    _patch_fetch(monkeypatch)
    _patch_extract(monkeypatch, full)

    out = await fetch_url(_url())

    assert "truncated" in out
    assert len(_saved_path(out).read_text()) == len(full)
    assert len(out) < len(full)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_non_web_content_saved_and_path_returned(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-web content (e.g. a PDF) is saved to a file and its path returned."""
    _patch_fetch(
        monkeypatch,
        content_type="application/pdf", body=b"%PDF-1.4 binary bytes",
    )

    out = await fetch_url(_url())

    saved = _saved_path(out)
    assert saved.suffix == ".pdf"
    assert saved.read_bytes() == b"%PDF-1.4 binary bytes"
    assert "application/pdf" in out


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_http_error_returns_message(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 4xx/5xx status returns a plain blocked message, not raise."""
    _patch_fetch(monkeypatch, status=403, body="forbidden")

    out = await fetch_url(_url())

    assert "HTTP 403" in out
    assert "full browser" in out


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_bot_wall_returns_message(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 200 interstitial page is recognised as a bot wall, not extracted."""
    _patch_fetch(
        monkeypatch,
        body="<html><title>Just a moment...</title><body>checking</body></html>",
    )

    out = await fetch_url(_url())

    assert "anti-bot" in out.lower()
    assert "full browser" in out


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_network_error_returns_message(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A network failure returns a plain message instead of raising."""
    _patch_fetch(
        monkeypatch,
        exc=requests_exceptions.ConnectionError("connection refused"),
    )

    out = await fetch_url(_url())

    assert "Could not fetch" in out
    assert "full browser" in out


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_no_extractable_content_returns_message(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When trafilatura finds no content, a plain message is returned."""
    _patch_fetch(monkeypatch)
    _patch_extract(monkeypatch, None)

    out = await fetch_url(_url())

    assert "No readable content" in out
    assert "full browser" in out


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_plain_text_passthrough(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """text/plain content is returned as-is without extraction."""
    _patch_fetch(
        monkeypatch,
        content_type="text/plain", body="raw plain text body",
    )
    # Extraction must not be consulted for text/plain.
    _patch_extract(monkeypatch, None)

    out = await fetch_url(_url())

    assert "raw plain text body" in out


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_markdown_passthrough(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """text/markdown content is returned as-is, not run through extraction."""
    _patch_fetch(
        monkeypatch,
        content_type="text/markdown",
        body="# Title\n\nAlready markdown, [link](https://x.test).",
    )
    # Extraction must not touch already-markdown content.
    _patch_extract(monkeypatch, None)

    out = await fetch_url(_url())

    assert "# Title" in out
    assert "[link](https://x.test)" in out


_ARTICLE_HTML = """<html><head><title>Guide</title></head><body>
<nav>Home About Contact</nav>
<article>
<h1>Installing the Widget</h1>
<p>The widget is a small component you add to any page. It is designed to be
lightweight and easy to integrate into existing projects without much fuss.</p>
<h2>Prerequisites</h2>
<p>Before you begin, make sure you have Node eighteen or higher installed.
See the official <a href="https://nodejs.org/download">Node download page</a>.</p>
<ul><li>Node 18 or newer</li><li>A package manager</li></ul>
</article>
<footer>Copyright 2026</footer>
</body></html>"""


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fetch_url_real_extraction_produces_markdown(
    fetch_url,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end with real trafilatura: markdown structure and links survive,
    page chrome is stripped."""
    _patch_fetch(monkeypatch, body=_ARTICLE_HTML)

    out = await fetch_url(_url())

    assert "# Installing the Widget" in out
    assert "## Prerequisites" in out
    assert "[Node download page](https://nodejs.org/download)" in out
    # nav / footer chrome is dropped by the extractor
    assert "Home About Contact" not in out
    assert "Copyright 2026" not in out
