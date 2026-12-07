"""Navigating a tab to a file saves it as a download; pages stay pages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from browser import Browser
from settings import BrowserToolsConfig

VIEWER_HTML = b"<!doctype html><html><body><embed name='X' src='about:blank' type='application/pdf'></body></html>"


class _Response:
    def __init__(self, url: str, content_type: str, body: bytes, frame: Any = None) -> None:
        self.url = url
        self.status = 200
        self.headers = {"content-type": content_type} if content_type else {}
        self.frame = frame
        self._body = body
        self.disposed = False

    async def body(self) -> bytes:
        return self._body

    async def dispose(self) -> None:
        self.disposed = True


class _Requests:
    def __init__(self, raw: bytes | Exception) -> None:
        self.raw = raw
        self.fetched: list[str] = []

    async def get(self, url: str) -> _Response:
        self.fetched.append(url)
        if isinstance(self.raw, Exception):
            raise self.raw
        return _Response(url, "application/pdf", self.raw)


class _Context:
    def __init__(self, page: _Page) -> None:
        self.pages = [page]
        self.request = page.requests

    def on(self, _event: str, _callback: Any) -> None:
        return None


class _Frame:
    def __init__(self, page: _Page) -> None:
        self.page = page

    async def evaluate(self, script: str) -> Any:
        if "innerWidth" in script:
            return {"width": 1280, "height": 800}
        return False


class _Page:
    def __init__(self, content_type: str, body: bytes, raw: bytes | Exception = b"") -> None:
        self.url = "https://site.test/start"
        self.main_frame = _Frame(self)
        self.frames = [self.main_frame]
        self.requests = _Requests(raw)
        self.context = self
        self.request = self.requests
        self._content_type = content_type
        self._body = body

    def is_closed(self) -> bool:
        return False

    def on(self, _event: str, _callback: Any) -> None:
        return None

    async def goto(self, url: str, **_kwargs: Any) -> _Response:
        self.url = url
        return _Response(url, self._content_type, self._body, frame=self.main_frame)

    async def wait_for_load_state(self, *_args: Any, **_kwargs: Any) -> None:
        return None


async def _navigate(downloads: Path, url: str, content_type: str, body: bytes, raw: bytes | Exception = b""):
    page = _Page(content_type, body, raw)
    browser = Browser(_Context(page), downloads_dir=str(downloads), config=BrowserToolsConfig())  # type: ignore[arg-type]
    result = await browser.navigate(url, tab=browser.get_tab(1))
    return result, page


@pytest.mark.unit
@pytest.mark.parametrize("content_type", [
    "application/pdf",
    "Application/PDF; charset=utf-8",
    "image/png",
    "application/zip",
    "application/octet-stream",
])
async def test_file_responses_are_saved_as_downloads(tmp_path, content_type):
    body = b"%PDF-1.4 file bytes" if "pdf" in content_type.lower() else b"\x89 file bytes"

    result, _page = await _navigate(tmp_path, "https://site.test/files/report.bin", content_type, body)

    assert result.download is not None
    assert result.download.filename == "report.bin"
    assert result.download.content_type == content_type
    assert result.download.size_bytes == len(body)
    assert Path(result.download.path) == tmp_path / "report.bin"
    assert (tmp_path / "report.bin").read_bytes() == body


@pytest.mark.unit
@pytest.mark.parametrize("content_type", [
    "text/html",
    "text/html; charset=utf-8",
    "application/xhtml+xml",
    "application/json",
    "text/plain",
    "application/xml",
    "text/csv",
    "application/javascript",
    "text/css",
    "image/svg+xml",
    "application/wasm",
    "",
])
async def test_page_responses_are_not_downloads(tmp_path, content_type):
    result, _page = await _navigate(tmp_path, "https://site.test/page", content_type, b"<html></html>")

    assert result.download is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
async def test_pdf_returned_as_viewer_html_is_fetched_again_as_raw_bytes(tmp_path):
    raw = b"%PDF-1.4 real pdf content"
    url = "https://site.test/docs/report.pdf"

    result, page = await _navigate(tmp_path, url, "application/pdf", VIEWER_HTML, raw)

    assert page.requests.fetched == [url]
    assert result.download is not None
    assert result.download.size_bytes == len(raw)
    assert (tmp_path / "report.pdf").read_bytes() == raw


@pytest.mark.unit
async def test_real_pdf_bytes_are_not_fetched_again(tmp_path):
    body = b"%PDF-1.4 real pdf content"

    _result, page = await _navigate(tmp_path, "https://site.test/report.pdf", "application/pdf", body)

    assert page.requests.fetched == []
    assert (tmp_path / "report.pdf").read_bytes() == body


@pytest.mark.unit
async def test_failed_refetch_keeps_the_original_body(tmp_path):
    result, _page = await _navigate(
        tmp_path, "https://site.test/report.pdf", "application/pdf", VIEWER_HTML, OSError("offline"),
    )

    assert result.download is not None
    assert (tmp_path / "report.pdf").read_bytes() == VIEWER_HTML


@pytest.mark.unit
async def test_existing_file_name_gets_a_unique_suffix(tmp_path):
    (tmp_path / "report.pdf").write_bytes(b"existing")

    result, _page = await _navigate(tmp_path, "https://site.test/report.pdf", "application/pdf", b"%PDF-1.4 new")

    assert result.download is not None
    assert result.download.filename.startswith("report_")
    assert result.download.filename.endswith(".pdf")
    assert (tmp_path / "report.pdf").read_bytes() == b"existing"
    assert Path(result.download.path).read_bytes() == b"%PDF-1.4 new"


@pytest.mark.unit
async def test_url_without_usable_name_gets_a_generated_name(tmp_path):
    result, _page = await _navigate(tmp_path, f"https://site.test/{'x' * 201}", "image/png", b"\x89PNG")

    assert result.download is not None
    assert result.download.filename.endswith(".png")
    assert len(result.download.filename) < 50
