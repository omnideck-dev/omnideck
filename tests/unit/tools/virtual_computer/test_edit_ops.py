"""Unit tests for edit operations: replace_in_file and insert_text."""

from __future__ import annotations

from pathlib import Path
import tempfile

import pytest

from tools import replace_in_file, write_file


@pytest.mark.unit
def test_replace_in_file_literal() -> None:
    """Literal replacement replaces all occurrences."""
    with tempfile.TemporaryDirectory() as tmp_home:
        target = str(Path(tmp_home) / "t.txt")
        write_file(target, "one two two three")
        r1 = replace_in_file(target, "two", "TWO")
        assert r1.success and r1.replacements == 2
        after_r1 = Path(target).read_text(encoding="utf-8")
        assert after_r1 == "one TWO TWO three"


@pytest.mark.unit
def test_replace_in_file_zero_replacements_no_write() -> None:
    """Zero replacements still returns success but does not alter file."""
    with tempfile.TemporaryDirectory() as tmp_home:
        target = str(Path(tmp_home) / "z.txt")
        write_file(target, "no matches here")
        res = replace_in_file(target, "absent", "X")
        assert res.success is True
        assert res.replacements == 0
        content = Path(target).read_text(encoding="utf-8")
        assert content == "no matches here"


@pytest.mark.unit
def test_replace_in_file_file_not_found_and_binary() -> None:
    """Handle missing and binary files with clear errors."""
    with tempfile.TemporaryDirectory() as tmp_home:
        missing = str(Path(tmp_home) / "missing.txt")
        nf = replace_in_file(missing, "a", "b")
        assert nf.success is False and nf.error == "file not found"
        assert nf.file_path == missing

        bin_path = str(Path(tmp_home) / "bin.dat")
        Path(bin_path).write_bytes(b"\x00\x01\x02binary\x00data")
        bf = replace_in_file(bin_path, "a", "b")
        assert bf.success is False and bf.error == "binary file not supported"
        assert bf.file_path == bin_path
