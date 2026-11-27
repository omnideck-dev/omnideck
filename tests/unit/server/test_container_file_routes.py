"""The container-home file read/write routes.

Read and write share one home-directory jail: paths that escape it are
forbidden, and both act only on files that already exist. Write overwrites
the target with the request body.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from yarl import URL

pytestmark = pytest.mark.unit


@pytest.fixture
def jail(vc_home: Path) -> Path:
    """A home folder with a secret file beside it, outside the jail."""
    (vc_home.parent / "secret.txt").write_text("keep")
    return vc_home


def _url(home: Path, path: str) -> str:
    return f"{home}/{path}"


def _escaping(client, home: Path) -> URL:
    """A URL whose ``..`` reaches the server as written, not normalized away by the client."""
    return URL(f"{str(client.make_url('')).rstrip('/')}{home}/../secret.txt", encoded=True)


async def test_read_serves_existing_file(start_server, jail: Path) -> None:
    (jail / "notes.md").write_text("hello")
    client = await start_server()
    response = await client.get(_url(jail, "notes.md"))
    assert response.status == 200
    assert await response.text() == "hello"


async def test_legacy_prefix_reads_the_same_file(start_server, jail: Path) -> None:
    (jail / "notes.md").write_text("hello")
    client = await start_server()
    response = await client.get("/home/computron/notes.md")
    assert await response.text() == "hello"


async def test_read_rejects_path_traversal(start_server, jail: Path) -> None:
    client = await start_server()
    response = await client.session.get(_escaping(client, jail))
    assert response.status == 403


async def test_read_missing_file_returns_404(start_server, jail: Path) -> None:
    client = await start_server()
    assert (await client.get(_url(jail, "nope.txt"))).status == 404


async def test_write_overwrites_existing_file(start_server, jail: Path) -> None:
    target = jail / "notes.md"
    target.write_text("old")
    client = await start_server()
    response = await client.put(_url(jail, "notes.md"), data=b"# new content")
    assert response.status == 200
    assert (await response.json())["ok"] is True
    assert target.read_text() == "# new content"


async def test_write_rejects_path_traversal(start_server, jail: Path) -> None:
    client = await start_server()
    response = await client.session.put(_escaping(client, jail), data=b"hacked")
    assert response.status == 403
    assert (jail.parent / "secret.txt").read_text() == "keep"


async def test_write_missing_file_returns_404_and_creates_nothing(start_server, jail: Path) -> None:
    client = await start_server()
    response = await client.put(_url(jail, "does-not-exist.txt"), data=b"x")
    assert response.status == 404
    assert not (jail / "does-not-exist.txt").exists()
