# this_file: src/pyxplod/file_utils.py
"""File discovery, path validation and output naming."""

import keyword
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import TypeAlias

from loguru import logger

from pyxplod.utils import to_snake_case

PYCACHE_DIR = "__pycache__"
PYTHON_SUFFIX = ".py"

# Lowercase file names that are taken, for each output directory.
TakenNames: TypeAlias = dict[Path, set[str]]


def find_python_files(directory: Path) -> list[Path]:
    """Return all Python files below a directory, sorted, without `__pycache__`."""
    return sorted(
        path
        for path in directory.rglob(f"*{PYTHON_SUFFIX}")
        if path.is_file() and PYCACHE_DIR not in path.relative_to(directory).parts
    )


def reserve_output_names(python_files: Iterable[Path], input_root: Path, output_base: Path) -> TakenNames:
    """Collect the names that generated files must avoid.

    These are the input modules themselves, and packages: Python prefers the
    package `demo_helper/` to a generated `demo_helper.py`. Names are lowercase,
    because the default macOS and Windows file systems ignore case.
    """
    taken: TakenNames = {}
    for python_file in python_files:
        relative_path = python_file.relative_to(input_root)
        packages = relative_path.parents[:-1]  # The last parent is the root itself.
        for module in (relative_path, *(package.with_name(f"{package.name}{PYTHON_SUFFIX}") for package in packages)):
            target = output_base / module
            taken.setdefault(target.parent, set()).add(target.name.lower())
    return taken


def generate_filename(
    base_name: str, def_name: str, existing_files: set[str], avoid_modules: Collection[str] = ()
) -> str:
    """Pick a free file name for an extracted definition and record it as taken.

    Args:
        base_name: Stem of the original module, or "" for no prefix (`dirs` method)
        def_name: Name of the class or function
        existing_files: Lowercase names already used in the directory; updated in place
        avoid_modules: Module names that would hide something in the package

    Returns:
        `base_def_name.py`, with `_2`, `_3`, ... appended when that is taken
    """
    stem = f"{base_name}_{to_snake_case(def_name)}" if base_name else to_snake_case(def_name)
    if keyword.iskeyword(stem):
        stem += "_"  # `from .class import Class` is a syntax error.

    candidate = stem
    counter = 2
    while f"{candidate}{PYTHON_SUFFIX}".lower() in existing_files or candidate in avoid_modules:
        candidate = f"{stem}_{counter}"
        counter += 1

    filename = f"{candidate}{PYTHON_SUFFIX}"
    existing_files.add(filename.lower())
    return filename


def validate_paths(input_path: Path, output_path: Path) -> bool:
    """Check the input and output directories and log the first problem found."""
    if not input_path.exists():
        logger.error(f"Input path does not exist: {input_path}")
        return False

    if not input_path.is_dir():
        logger.error(f"Input path is not a directory: {input_path}")
        return False

    if output_path.exists() and not output_path.is_dir():
        logger.error(f"Output path exists but is not a directory: {output_path}")
        return False

    # Old results could hide new ones, and links could lead back to the sources.
    if output_path.exists() and any(output_path.iterdir()):
        logger.error(f"Output directory is not empty: {output_path}")
        return False

    # When one directory contains the other, results can overwrite sources.
    source, target = input_path.resolve(), output_path.resolve()
    if target.is_relative_to(source) or source.is_relative_to(target):
        logger.error(f"Input and output directories must not contain each other: {input_path}, {output_path}")
        return False

    return True
