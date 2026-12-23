# this_file: tests/test_file_utils.py
"""Tests for file discovery, naming and path validation."""

from pathlib import Path

from pyxplod.file_utils import find_python_files, generate_filename, reserve_output_names, validate_paths


def test_generate_filename_when_no_base_then_no_prefix() -> None:
    """The `dirs` method needs no prefix."""
    assert generate_filename("", "MyClass", set()) == "my_class.py"


def test_generate_filename_when_keyword_then_importable() -> None:
    """`class.py` could never be imported by name."""
    assert generate_filename("", "Class", set()) == "class_.py"


def test_generate_filename_when_module_must_be_avoided_then_numbered() -> None:
    """A submodule must not hide a package attribute."""
    assert generate_filename("", "Console", set(), {"console"}) == "console_2.py"


def test_find_python_files_when_parent_is_named_pycache_then_still_found(tmp_path: Path) -> None:
    """Only `__pycache__` below the input directory matters."""
    root = tmp_path / "__pycache__" / "project"
    (root / "__pycache__").mkdir(parents=True)
    (root / "directory.py").mkdir()
    (root / "a.py").touch()
    (root / "__pycache__" / "b.py").touch()
    assert find_python_files(root) == [root / "a.py"]


def test_reserve_output_names_when_nested_then_includes_modules_and_packages(tmp_path: Path) -> None:
    """Inputs reserve their own name, and packages reserve the module name they would hide."""
    root, out = tmp_path / "in", tmp_path / "out"
    taken = reserve_output_names([root / "A.py", root / "pkg" / "sub" / "b.py"], root, out)
    assert taken == {out: {"a.py", "pkg.py"}, out / "pkg": {"sub.py"}, out / "pkg" / "sub": {"b.py"}}


def test_validate_paths_when_output_not_empty_then_rejected(tmp_path: Path) -> None:
    """A stale package `mod/` would hide a new `mod.py`, and a link could overwrite a source."""
    source, target = tmp_path / "in", tmp_path / "out"
    source.mkdir()
    target.mkdir()
    assert validate_paths(source, target)
    (target / "old.py").touch()
    assert not validate_paths(source, target)


def test_validate_paths_when_directories_overlap_then_rejected(tmp_path: Path) -> None:
    """With `app/app/x.py`, exploding `app` into its parent would overwrite `app/x.py`."""
    assert not validate_paths(tmp_path, tmp_path.parent)
    assert not validate_paths(tmp_path, tmp_path)
    assert not validate_paths(tmp_path, tmp_path / "out")
