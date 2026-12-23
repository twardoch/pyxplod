# this_file: src/pyxplod/cli.py
"""Command line interface for pyxplod."""

from pathlib import Path

import fire
from loguru import logger
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn

from pyxplod.file_utils import find_python_files, reserve_output_names, validate_paths
from pyxplod.processors import process_python_file, process_python_file_dirs

PROCESSORS = {"files": process_python_file, "dirs": process_python_file_dirs}

# Messages and progress go to stderr, so stdout stays free for piping.
console = Console(stderr=True)


def _configure_logging(*, verbose: bool) -> None:
    """Send log messages through Rich, so they do not break the progress bar."""

    def write(message: str) -> None:
        # No markup: a path such as "[old]/x.py" is not a Rich tag.
        console.print(message, end="", markup=False, highlight=False, soft_wrap=True)

    logger.remove()
    logger.add(
        write,
        format="{time:HH:mm:ss} | {level} | {message}" if verbose else "{message}",
        level="DEBUG" if verbose else "INFO",
    )


def main(input_dir: str, output_dir: str, method: str = "files", *, verbose: bool = False) -> None:
    """Explode a Python project: move classes and functions into separate files.

    Args:
        input_dir: Directory with the Python files to explode; it is not modified
        output_dir: Directory for the result, outside input_dir; created when missing
        method: 'files' puts new files next to each module, 'dirs' turns modules into packages
        verbose: Log every step

    Raises:
        SystemExit: With code 1 for invalid arguments, or when a file cannot be processed
    """
    _configure_logging(verbose=verbose)

    if method not in PROCESSORS:
        logger.error(f"Invalid method '{method}'. Must be one of: {', '.join(PROCESSORS)}.")
        raise SystemExit(1)

    # Fire turns an argument such as `2024` into an int, hence str().
    input_path = Path(str(input_dir)).resolve()
    output_path = Path(str(output_dir)).resolve()
    if not validate_paths(input_path, output_path):
        raise SystemExit(1)

    python_files = find_python_files(input_path)
    if not python_files:
        logger.warning(f"No Python files found in {input_path}")
        return

    logger.info(f"Found {len(python_files)} Python files to process")
    failed = _process_files(python_files, input_path, output_path, method)

    logger.info(f"Exploded {len(python_files) - failed} files to {output_path} using method '{method}'")
    if failed:
        logger.error(f"{failed} files failed and are missing from the output")
        raise SystemExit(1)


def _process_files(python_files: list[Path], input_path: Path, output_path: Path, method: str) -> int:
    """Process all files behind a progress bar and return the number of failures."""
    process = PROCESSORS[method]
    taken = reserve_output_names(python_files, input_path, output_path)
    failed = 0
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        console=console,
        transient=True,
    ) as progress:
        for python_file in progress.track(python_files, description="Processing files..."):
            try:
                failed += not process(python_file, output_path, input_path, taken)
            except (OSError, RecursionError) as error:
                # One unwritable or absurdly nested file must not stop the rest.
                logger.error(f"Failed to process {python_file}: {error}")
                failed += 1
    return failed


def app() -> None:
    """Run the command line interface; the `pyxplod` script and `python -m pyxplod` call this."""
    fire.Fire(main, name="pyxplod")
