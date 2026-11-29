"""Unit tests for read operations: read_file, head, tail."""

from __future__ import annotations

from pathlib import Path
import tempfile

import pytest

from tools import read_file, write_file


@pytest.mark.unit
def test_read_file_full_and_range() -> None:
    with tempfile.TemporaryDirectory() as tmp_home:
        target = str(Path(tmp_home) / "a.txt")
        write_file(target, "one\n two\nthree\n")
        full = read_file(target)
        # Content now includes cat-n style line numbers
        assert full.success
        assert full.content is not None
        assert "one\n" in full.content
        assert "two\n" in full.content
        assert "three\n" in full.content
        assert full.content.startswith("     1\t")
        r = read_file(target, start=2, end=2)
        assert r.success
        assert r.content is not None
        assert "two\n" in r.content
        assert r.content.startswith("     2\t")
