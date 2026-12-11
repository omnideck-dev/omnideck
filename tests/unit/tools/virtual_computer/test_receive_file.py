"""Tests for the receive_attachment function."""

import base64
from pathlib import Path

import pytest

from tools import receive_attachment

pytestmark = [pytest.mark.unit]


@pytest.fixture()
def uploads(tmp_path: Path) -> Path:
    return tmp_path / "uploads"


def test_receive_attachment_writes_file(uploads):
    """Verify that a file is decoded and written to the uploads directory."""
    content = b"hello world"
    encoded = base64.b64encode(content).decode()
    path = receive_attachment(encoded, "text/plain", "hello.txt", home_dir=uploads.parent)
    assert path == str(uploads / "hello.txt")
    assert (uploads / "hello.txt").read_bytes() == content


def test_receive_attachment_generates_name_when_missing(uploads):
    """Verify that a UUID-based name with correct extension is generated."""
    content = b"PNG data"
    encoded = base64.b64encode(content).decode()
    path = receive_attachment(encoded, "image/png", home_dir=uploads.parent)
    assert path.startswith(str(uploads))
    assert path.endswith(".png")
    filename = Path(path).name
    assert (uploads / filename).exists()


def test_receive_attachment_handles_collision(uploads):
    """Verify that colliding filenames get a unique suffix."""
    uploads.mkdir(parents=True)
    (uploads / "test.txt").write_bytes(b"existing")
    content = b"new content"
    encoded = base64.b64encode(content).decode()
    path = receive_attachment(encoded, "text/plain", "test.txt", home_dir=uploads.parent)
    assert path != str(uploads / "test.txt")
    assert "test_" in path
