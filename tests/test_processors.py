# this_file: tests/test_processors.py
"""Tests for the generated files: layout, names and special cases.

Whether the generated code still works is tested in `test_behaviour.py`.
"""

from pathlib import Path

import pytest

from pyxplod.processors import process_python_file, process_python_file_dirs

FUNCTION = "def f():\n    return 1\n"


def explode(tmp_path: Path, name: str, files: dict[str, str], *, dirs: bool = False) -> dict[str, str]:
    """Write input files, process the one called `name`, and return the output files."""
    source, target = tmp_path / "in", tmp_path / "out"
    for path, code in files.items():
        (source / path).parent.mkdir(parents=True, exist_ok=True)
        (source / path).write_text(code)
    process = process_python_file_dirs if dirs else process_python_file
    assert process(source / name, target, source)
    return {path.relative_to(target).as_posix(): path.read_text() for path in target.rglob("*.py")}


def test_files_when_variables_shared_then_common_module_is_per_module(tmp_path: Path) -> None:
    """Two modules in one directory must not share a common module."""
    output = explode(tmp_path, "mod.py", {"mod.py": f"X = 1\nZ = 3\nY = 2\n{FUNCTION}def g():\n    return X + Y\n"})
    assert output["mod_common.py"] == '"""Variables shared across the exploded modules."""\nX = 1\nY = 2\n'
    assert output["mod_g.py"] == "from mod_common import X, Y\n\ndef g():\n    return X + Y\n"
    assert output["mod.py"] == ("from mod_common import X, Y\nZ = 3\nfrom mod_f import f\nfrom mod_g import g\n")


def test_files_when_generated_name_is_an_input_then_numbered(tmp_path: Path) -> None:
    """Generated files must not overwrite, or be hidden by, other modules and packages."""
    files = {
        "mod.py": f"X = 1\n{FUNCTION}def g():\n    return X\n",
        "mod_f.py": "",
        "mod_common.py": "",
        "mod_g/__init__.py": "",
    }
    assert explode(tmp_path, "mod.py", files).keys() == {"mod.py", "mod_common_2.py", "mod_f_2.py", "mod_g_2.py"}


@pytest.mark.parametrize("dirs", [False, True])
def test_any_method_when_stem_is_not_an_identifier_then_nothing_lost(tmp_path: Path, dirs: bool) -> None:  # noqa: FBT001
    """`my-script.py` cannot have importable siblings, but it can become a package."""
    output = explode(tmp_path, "my-script.py", {"my-script.py": FUNCTION}, dirs=dirs)
    expected = {"my-script/__init__.py", "my-script/f.py"} if dirs else {"my-script.py"}
    assert output.keys() == expected
    assert FUNCTION in output.values()


@pytest.mark.parametrize(
    ("name", "files"),
    [
        ("__main__.py", {"__main__.py": FUNCTION}),
        ("mod.py", {"mod.py": FUNCTION, "mod/__init__.py": ""}),
        ("mod.py", {"mod.py": f"HERE = __file__\n{FUNCTION}"}),
    ],
)
def test_dirs_when_package_would_break_module_then_uses_files_method(
    tmp_path: Path, name: str, files: dict[str, str]
) -> None:
    """Special names, name clashes with a package and `__file__` rule out a package."""
    output = explode(tmp_path, name, files, dirs=True)
    assert output.keys() == {name, f"{Path(name).stem}_f.py"}


@pytest.mark.parametrize("name", ["setup.py", "conftest.py", "test_mod.py", "mod_test.py"])
@pytest.mark.parametrize("dirs", [False, True])
def test_any_method_when_tool_expects_file_then_copied(tmp_path: Path, name: str, dirs: bool) -> None:  # noqa: FBT001
    """Pytest finds fixtures and tests by file, and setuptools runs `setup.py`."""
    assert explode(tmp_path, name, {name: FUNCTION}, dirs=dirs) == {name: FUNCTION}


def test_dirs_when_file_would_hide_a_builtin_then_numbered(tmp_path: Path) -> None:
    """`mod/list.py` would replace `list` inside `mod/__init__.py`."""
    output = explode(tmp_path, "mod.py", {"mod.py": "class List: pass\n"}, dirs=True)
    assert output.keys() == {"mod/__init__.py", "mod/list_2.py"}


def test_process_when_copied_then_permissions_are_kept(tmp_path: Path) -> None:
    """An executable script stays executable."""
    source = tmp_path / "in" / "tool.py"
    source.parent.mkdir()
    source.write_text("#!/usr/bin/env python3\nprint()\n")
    source.chmod(0o755)
    process_python_file(source, tmp_path / "out", source.parent)
    assert (tmp_path / "out" / "tool.py").stat().st_mode == source.stat().st_mode


def test_process_when_bytes_are_not_utf8_then_encoding_comment_is_honoured(tmp_path: Path) -> None:
    """PEP 263 source files are read correctly and written as UTF-8."""
    source = tmp_path / "in" / "mod.py"
    source.parent.mkdir()
    source.write_bytes("# coding: latin-1\ndef f():\n    return 'é'\n".encode("latin-1"))
    assert process_python_file(source, tmp_path / "out", source.parent)
    assert "'é'" in (tmp_path / "out" / "mod_f.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("process", [process_python_file, process_python_file_dirs])
@pytest.mark.parametrize("content", [b"def f(:", b"x = 1\x00", b"return 1", None])
def test_process_when_unreadable_then_returns_false(tmp_path: Path, process: object, content: bytes | None) -> None:
    """Syntax errors, null bytes and missing files are reported, and nothing is written."""
    source = tmp_path / "in" / "mod.py"
    source.parent.mkdir()
    if content is not None:
        source.write_bytes(content)
    assert callable(process)
    assert process(source, tmp_path / "out", source.parent) is False
    assert not (tmp_path / "out").exists()
