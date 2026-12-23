# this_file: tests/test_cli.py
"""Tests for the command line interface."""

import sys
from pathlib import Path

import pytest

from pyxplod import cli


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Create an input directory with one module."""
    source = tmp_path / "in"
    source.mkdir()
    (source / "mod.py").write_text("def f():\n    return 1\n")
    return source


@pytest.mark.parametrize(("method", "expected"), [("files", "mod_f.py"), ("dirs", "mod/f.py")])
def test_main_when_valid_then_explodes(
    project: Path, tmp_path: Path, method: str, expected: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both methods work and report to stderr."""
    cli.main(str(project), str(tmp_path / "out"), method)
    assert (tmp_path / "out" / expected).is_file()
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"Exploded 1 files to {tmp_path / 'out'}" in captured.err


def test_main_when_verbose_then_logs_details(project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Debug messages appear only with --verbose."""
    cli.main(str(project), str(tmp_path / "out"), verbose=True)
    assert "| DEBUG | Extracted 1 definitions" in capsys.readouterr().err


@pytest.mark.parametrize(("source", "method"), [("in", "nope"), ("missing", "files")])
def test_main_when_invalid_arguments_then_exits_with_1(project: Path, tmp_path: Path, source: str, method: str) -> None:
    """Scripts can detect the failure, and nothing is written."""
    with pytest.raises(SystemExit) as error:
        cli.main(str(project.with_name(source)), str(tmp_path / "out"), method)
    assert error.value.code == 1
    assert not (tmp_path / "out").exists()


def test_main_when_no_python_files_then_only_warns(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An empty input is not an error."""
    (tmp_path / "in").mkdir()
    cli.main(str(tmp_path / "in"), str(tmp_path / "out"))
    assert "No Python files found" in capsys.readouterr().err


def test_main_when_one_file_is_broken_then_processes_rest_and_exits_with_1(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A broken file is reported and not counted as a success."""
    (project / "[broken].py").write_text("def f(:\n")
    with pytest.raises(SystemExit) as error:
        cli.main(str(project), str(tmp_path / "out"))
    assert error.value.code == 1
    assert (tmp_path / "out" / "mod_f.py").is_file()
    messages = capsys.readouterr().err
    assert "[broken].py" in messages
    assert "Exploded 1 files" in messages
    assert "1 files failed" in messages


def test_main_when_writing_fails_then_reports_and_exits_with_1(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk is an error message, not a crash."""

    def fail(*_: object) -> bool:
        raise OSError

    monkeypatch.setitem(cli.PROCESSORS, "files", fail)
    with pytest.raises(SystemExit):
        cli.main(str(project), str(tmp_path / "out"))
    assert "Failed to process" in capsys.readouterr().err


def test_app_when_called_then_parses_arguments(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The entry point reads sys.argv; Fire turns the output name into an int."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pyxplod", str(project), "2024", "--method=dirs"])
    cli.app()
    assert (tmp_path / "2024" / "mod" / "f.py").is_file()
