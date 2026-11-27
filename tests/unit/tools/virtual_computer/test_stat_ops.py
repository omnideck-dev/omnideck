"""Unit tests for stat_ops wrappers: exists, is_file, is_dir."""

from __future__ import annotations

from pathlib import Path
import tempfile

import pytest

from tools import write_file
from tools import virtual_computer as vc


@pytest.mark.unit
def test_exists_file_and_dir() -> None:
    with tempfile.TemporaryDirectory() as tmp_home:
        f = str(Path(tmp_home) / "c.txt")
        d = str(Path(tmp_home) / "pkg" / "sub")
        write_file(f, "x")
        vc.make_dirs(d)
        assert vc.exists(f).exists
        assert vc.is_file(f).is_file
        assert vc.is_dir(str(Path(tmp_home) / "pkg")).is_dir
