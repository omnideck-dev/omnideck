"""Tests for list_dir using absolute paths."""

from pathlib import Path

import pytest

from tools import list_dir
from tools import virtual_computer as vc


@pytest.mark.unit
def test_list_dir_without_hidden_files(tmp_path: Path):
    """Test list_dir excludes hidden files by default."""
    # Create test files and directories
    (tmp_path / "visible_file.txt").write_text("content")
    (tmp_path / ".hidden_file.txt").write_text("secret")
    (tmp_path / "visible_dir").mkdir()
    (tmp_path / ".hidden_dir").mkdir()

    result = list_dir(str(tmp_path), include_hidden=False)

    assert isinstance(result, vc.DirectoryReadResult)
    assert result.type == "directory"

    entry_names = {entry.name for entry in result.entries}
    assert "visible_file.txt" in entry_names
    assert "visible_dir" in entry_names
    assert ".hidden_file.txt" not in entry_names
    assert ".hidden_dir" not in entry_names


@pytest.mark.unit
def test_list_dir_with_hidden_files(tmp_path: Path):
    """Test list_dir includes hidden files when include_hidden=True."""
    # Create test files and directories
    (tmp_path / "visible_file.txt").write_text("content")
    (tmp_path / ".hidden_file.txt").write_text("secret")
    (tmp_path / "visible_dir").mkdir()
    (tmp_path / ".hidden_dir").mkdir()

    result = list_dir(str(tmp_path), include_hidden=True)

    assert isinstance(result, vc.DirectoryReadResult)
    assert result.type == "directory"

    entry_names = {entry.name for entry in result.entries}
    assert "visible_file.txt" in entry_names
    assert "visible_dir" in entry_names
    assert ".hidden_file.txt" in entry_names
    assert ".hidden_dir" in entry_names


@pytest.mark.unit
def test_list_dir_preserves_entry_types(tmp_path: Path):
    """Test list_dir preserves correct file vs directory types."""
    (tmp_path / "test_file.txt").write_text("content")
    (tmp_path / "test_dir").mkdir()

    result = list_dir(str(tmp_path))

    file_entry = next(e for e in result.entries if e.name == "test_file.txt")
    dir_entry = next(e for e in result.entries if e.name == "test_dir")

    assert file_entry.is_file is True
    assert file_entry.is_dir is False
    assert dir_entry.is_file is False
    assert dir_entry.is_dir is True


@pytest.mark.unit
def test_list_dir_on_file_raises_error(tmp_path: Path):
    """Test list_dir raises vc.ReadFileError when called on a file."""
    test_file = tmp_path / "test_file.txt"
    test_file.write_text("content")

    with pytest.raises(vc.ReadFileError, match="Path is not a directory"):
        list_dir(str(test_file))


@pytest.mark.unit
def test_list_dir_on_nonexistent_path_raises_error(tmp_path: Path):
    """Test list_dir raises vc.ReadFileError for nonexistent paths."""
    target = str(tmp_path / "nonexistent_directory")
    with pytest.raises(vc.ReadFileError, match="Path does not exist"):
        list_dir(target)


@pytest.mark.unit
def test_list_dir_empty_directory(tmp_path: Path):
    """Test list_dir handles empty directories correctly."""
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()

    result = list_dir(str(empty_dir))

    assert isinstance(result, vc.DirectoryReadResult)
    assert result.type == "directory"
    assert result.name == str(empty_dir)
    assert len(result.entries) == 0


@pytest.mark.unit
def test_list_dir_subdirectory(tmp_path: Path):
    """Test list_dir works with subdirectories."""
    subdir = tmp_path / "subdir"
    subdir.mkdir()
    (subdir / "file_in_subdir.txt").write_text("content")
    (subdir / ".hidden_in_subdir.txt").write_text("hidden")

    # Test without hidden files
    result = list_dir(str(subdir), include_hidden=False)
    entry_names = {entry.name for entry in result.entries}
    assert "file_in_subdir.txt" in entry_names
    assert ".hidden_in_subdir.txt" not in entry_names

    # Test with hidden files
    result_with_hidden = list_dir(str(subdir), include_hidden=True)
    entry_names_with_hidden = {entry.name for entry in result_with_hidden.entries}
    assert "file_in_subdir.txt" in entry_names_with_hidden
    assert ".hidden_in_subdir.txt" in entry_names_with_hidden
