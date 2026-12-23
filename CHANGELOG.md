# CHANGELOG

## [Unreleased]

## [1.0.4] - 2026-12-23

The releases up to 1.0.3 contained no code: the wheel held only `__version__.py`, and the `pyxplod`
command failed at once. This is the first release that works when installed from PyPI.

### Fixed

- The wheel and sdist contain the package. A global `include` in the Hatch config had excluded all modules.
- The `pyxplod` command reads its arguments. It called `main()` directly instead of going through Fire.
- Exploded code runs. Previously most modules failed with `NameError`, `SyntaxError` or `ImportError`, because
  - extracted definitions did not import the other definitions that they use,
  - annotated variables (`X: int = 1`) were not made available,
  - `from __future__` imports and the module docstring ended up below other code,
  - `import *` from the common module skipped names with a leading underscore,
  - all modules in a directory imported from the same `common.py`, whichever was written first,
  - relative imports pointed one package too low with `--method dirs`.
- Shared variables exist once. With `--method dirs`, each file had its own copy.
- Code that parses but does not compile, such as `return` outside a function, counts as a syntax error.
- Generated files no longer overwrite input modules, and no longer hide variables of the package.
- The exit code is 1 when the arguments are invalid or a file fails, and failed files no longer count as exploded.

### Added

- `async` functions are extracted.
- `planner.py` and `effects.py` decide what can move without changing the order in which code runs. Definitions that cannot move safely stay in the original module.
- Files that need no change are copied byte for byte, so they keep their comments.
- Source files with a PEP 263 encoding comment are read correctly.
- The output directory must be new or empty, and the input and output directories must not contain each other. Otherwise results could overwrite sources, or old results could hide new ones.
- `setup.py`, `conftest.py` and test modules are copied whole.
- Tests that run exploded code and compare it with the original, including pyxplod itself. Coverage is 100%.
- Type annotations for the whole code base, checked by mypy in strict mode, and a `py.typed` marker.
- CI and the release workflow install the built wheel and run it.

### Changed

- With `--method files`, the common module is named after its module: `mod_common.py` instead of `common.py`.
- Moved code is replaced by an import in the same place, so the order of the module stays the same.
- Modules at the top of the input directory import their parts absolutely, so they also work as scripts.
- With `--method dirs`, modules with nothing to extract, scripts, and modules that use `__file__` stay files.
- Messages and progress go to stderr.

### Removed

- `pyxplod.pyxplod`, a duplicate `processors` module, and unused dependency groups (Sphinx, benchmarks, isort, ...).
- The unpublished MkDocs site, which described environment variables that never existed.
- Rules and specifications of an unrelated project, code snapshots, and a duplicate set of workflows.

## [1.0.0] - [1.0.3] - 2025-2026

### Added

- **Common Module Support** (2025-07-25): Added automatic creation of `common.py` module to preserve shared imports, constants, and variables
  - Added `find_module_constants()` to detect module-level uppercase constants
  - Added `find_all_module_level_elements()` to categorize all module-level elements
  - Added `write_common_module()` to create a common module with shared elements
  - Enhanced `write_extracted_file()` to import from common module when available
  - Updated `process_python_file()` to create common.py and use it for imports
  - Handles edge case when common.py already exists by using alternative name
  - All extracted files now import from common module to access shared constants and imports
- Implemented scope resolution for module-level variables in both `files` and `dirs` methods (2025-05-27)
  - Added `find_module_variables()` function to detect module-level assignments
  - Enhanced `write_extracted_file()` to include required module variables in extracted files
  - Module variables like `console = Console()` are now properly included in extracted files
  - Improved import filtering to include imports needed by module variables

### Changed

- Updated `ast_utils.py` with multiple improvements for better module variable handling (2025-05-28)
- Enhanced `file_utils.py` for improved file processing (2025-05-28)
- Updated project documentation and planning files
- Reorganized TODO.md with sprint-based task organization
- Refined PLAN.md with clearer phase priorities and updated status
- Enhanced README.md with more comprehensive examples and professional formatting

### Refactored

- **Core Module Restructuring** (2025-05-27): The main `pyxplod.py` script has been significantly refactored into a more modular architecture to improve maintainability, readability, and testability.
  - Moved utility functions (e.g., `to_snake_case`) to `src/pyxplod/utils.py`.
  - Consolidated all AST (Abstract Syntax Tree) related functions into `src/pyxplod/ast_utils.py`.
  - Grouped file system operations, path validation, and filename generation logic into `src/pyxplod/file_utils.py`.
  - Centralized the core processing logic for both `files` and `dirs` methods (`process_python_file`, `process_python_file_dirs`) into `src/pyxplod/processors.py`.
  - Migrated the command-line interface logic, including the `main` function and `fire` integration, to `src/pyxplod/cli.py`.
  - The original `src/pyxplod/pyxplod.py` now serves as a thin entry point, re-exporting `main` from `cli.py`.
  - Updated `__init__.py` and `__main__.py` to reflect new module structure and `main` function location.
  - Ensured all internal imports and dependencies are correctly resolved across the new modules.

### Documentation

- Improved task tracking and project roadmap visibility
- Better organized development priorities by sprint cycles
- Added more detailed technical specifications for remaining features

## [0.3.0] - 2025-05-25

### Added

- Import optimization: Only include imports that are actually used in extracted files
- New `analyze_name_usage()` function to detect which names are referenced in code
- New `filter_imports_for_names()` function to filter imports based on usage analysis
- Improved decorator handling in import analysis
- Better handling of attribute imports (e.g., `os.path`)

### Fixed

- Fixed import duplication bug where all imports were copied to every extracted file
- Reduced extracted file sizes by 30-50% through smart import filtering

### Changed

- Enhanced verbose logging to show import filtering statistics
- Improved code documentation with detailed docstrings

## [0.2.0] - 2025-05-25

### Added

- New `--method dirs` option for alternative explosion strategy
- Creates package directories instead of flat file structure
- Generates `__init__.py` files that maintain API compatibility
- Simpler file naming without prefix in dirs method
- Tests for the new dirs method functionality

### Changed

- Default behavior now explicitly uses `--method files`
- Updated documentation to explain both methods

## [0.1.0] - 2025-05-25

### Added

- Initial implementation of `pyxplod` tool
- CLI interface with `--input`, `--output`, and `--verbose` arguments using `fire`
- Recursive Python file discovery in input directories
- AST-based parsing and modification of Python files
- Extraction of class and function definitions into separate files
- Automatic conversion to snake_case for generated filenames
- Filename deduplication to avoid conflicts
- Replacement of definitions with relative imports
- Preservation of directory structure in output
- Module-level imports preserved in extracted files
- Error handling for syntax errors and invalid files
- Comprehensive logging with `loguru`
- Progress bar display with `rich`
- Test suite with 79% code coverage
- Support for Python 3.10+

### Features

- Deterministically "explodes" Python projects into smaller files
- Each class and function gets its own file
- Original file structure is maintained with imports
- Handles edge cases gracefully (empty files, syntax errors, etc.)

### Technical Details

- Uses Python's `ast` module for accurate parsing and code generation
- Implements proper relative imports for split files
- Maintains Python syntax validity in all generated files
