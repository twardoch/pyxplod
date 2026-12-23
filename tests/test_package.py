# this_file: tests/test_package.py
"""Tests for the package surface: version, exports and entry points."""

import re
import runpy
import subprocess
import sys
from importlib.metadata import entry_points
from pathlib import Path

import pytest

import pyxplod
from pyxplod import cli


def test_version_when_built_then_comes_from_a_git_tag() -> None:
    """Without tags, hatch-vcs falls back to 0.x (as in a shallow CI checkout)."""
    assert re.match(r"[1-9]\d*\.\d+\.\d+", pyxplod.__version__)


def test_console_script_when_loaded_then_is_the_fire_app() -> None:
    """The script must go through Fire: `main` alone cannot read sys.argv."""
    (script,) = entry_points(group="console_scripts", name="pyxplod")
    assert script.load() is cli.app


def test_python_m_when_given_a_project_then_explodes_it(tmp_path: Path) -> None:
    """Smoke test: the real command line, end to end."""
    source = tmp_path / "in"
    source.mkdir()
    (source / "mod.py").write_text("def f():\n    return 1\n")
    command = [sys.executable, "-m", "pyxplod", str(source), str(tmp_path / "out"), "--method", "dirs", "--verbose"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert (tmp_path / "out" / "mod" / "f.py").read_text() == "def f():\n    return 1\n"


def test_main_module_when_run_then_calls_app(monkeypatch: pytest.MonkeyPatch) -> None:
    """`python -m pyxplod` starts the same app as the script."""
    calls: list[str] = []
    monkeypatch.setattr(cli, "app", lambda: calls.append("app"))
    runpy.run_module("pyxplod", run_name="__main__")
    assert calls == ["app"]
