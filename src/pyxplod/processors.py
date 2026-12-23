# this_file: src/pyxplod/processors.py
"""Write exploded modules, using the plan from `planner`.

Both methods share `_explode` and differ only in where the files go:

- `files`: `mod.py` + `mod_my_class.py` + `mod_common.py`
- `dirs`: `mod/__init__.py` + `mod/my_class.py` + `mod/common.py`

Moved code is replaced, in place, by an import. The order of everything else in
the original module stays the same.
"""

import ast
import shutil
from pathlib import Path

from loguru import logger

from pyxplod.ast_utils import (
    MODULE_NAME,
    analyze_name_usage,
    bound_names,
    create_import_statement,
    deepen_relative_imports,
    filter_imports_for_names,
    uses_module_name,
)
from pyxplod.effects import BUILTIN_NAMES
from pyxplod.file_utils import TakenNames, find_python_files, generate_filename, reserve_output_names
from pyxplod.planner import MODULE_LOCATION_NAMES, ModulePlan, plan_module

COMMON_NAME = "common"
COMMON_DOCSTRING = "Variables shared across the exploded modules."
PACKAGE_INIT = "__init__.py"
WHOLE_FILE_PATTERNS = ("conftest.py", "setup.py", "test_*.py", "*_test.py")


def process_python_file(input_file: Path, output_base: Path, input_root: Path, taken: TakenNames | None = None) -> bool:
    """Explode one file with the `files` method: new files sit next to the original.

    Args:
        input_file: Python file to process
        output_base: Root of the output tree
        input_root: Root of the input tree, which the output mirrors
        taken: Reserved output names, shared by all files of a run; computed when omitted

    Returns:
        False when the file cannot be read or parsed (the reason is logged)
    """
    tree = _parse(input_file)
    if tree is None:
        return False
    _process_as_files(input_file, tree, output_base, input_root, taken)
    return True


def process_python_file_dirs(
    input_file: Path, output_base: Path, input_root: Path, taken: TakenNames | None = None
) -> bool:
    """Explode one file with the `dirs` method: `mod.py` becomes the package `mod/`.

    Falls back to the `files` method where a package would break the module; see
    `_must_stay_a_file`. Takes and returns the same as `process_python_file`.
    """
    tree = _parse(input_file)
    if tree is None:
        return False
    if _is_kept_whole(input_file) or _must_stay_a_file(input_file, tree):
        logger.debug(f"Using the files method for {input_file}")
        _process_as_files(input_file, tree, output_base, input_root, taken)
        return True

    target = output_base / input_file.relative_to(input_root)
    deepen_relative_imports(tree)
    if not _explode(tree, target.with_suffix("") / PACKAGE_INIT, "", {PACKAGE_INIT}):
        _copy(input_file, target)
    return True


def _parse(input_file: Path) -> ast.Module | None:
    """Parse a file, or log why that failed and return None."""
    logger.debug(f"Processing: {input_file}")
    try:
        # Bytes, not text: ast then honours a BOM or a PEP 263 encoding comment.
        tree = ast.parse(input_file.read_bytes(), filename=str(input_file))
        compile(tree, str(input_file), "exec")  # Finds more errors, such as `return` outside a function.
        return tree
    except (SyntaxError, ValueError) as error:
        logger.error(f"Syntax error in {input_file}: {error}")
    except OSError as error:
        logger.error(f"Error reading {input_file}: {error}")
    return None


def _is_kept_whole(input_file: Path) -> bool:
    """Tell whether tools such as pytest and setuptools expect this file, with all its content."""
    return any(input_file.match(pattern) for pattern in WHOLE_FILE_PATTERNS)


def _must_stay_a_file(input_file: Path, tree: ast.Module) -> bool:
    """Tell whether turning a module into a package would change its meaning.

    That is so for `__init__.py`, `__main__.py` and the like, for a module next to
    a package of the same name, and for code that finds itself or its neighbours
    through `__file__`, `__package__` or `__name__`. The latter includes scripts:
    `python -m mod` cannot run a package. Only naming a logger is harmless.
    """
    is_special = input_file.stem.startswith("__") and input_file.stem.endswith("__")
    has_package = input_file.with_suffix("").is_dir()
    return bool(is_special or has_package or MODULE_LOCATION_NAMES & analyze_name_usage(tree)) or uses_module_name(tree)


def _is_top_level(input_file: Path, input_root: Path, tree: ast.Module) -> bool:
    """Tell whether a module is imported as `mod`, not as `package.mod`.

    Relative imports fail there. They also prove the opposite when the module has any.
    """
    has_relative_imports = any(isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(tree))
    is_in_package = input_file.with_name(PACKAGE_INIT).exists()
    return input_file.parent == input_root and not is_in_package and not has_relative_imports


def _names_in_package(directory: Path) -> frozenset[str]:
    """Return the names bound in a directory's `__init__.py`, if there is a valid one."""
    try:
        tree = ast.parse((directory / PACKAGE_INIT).read_bytes())
    except (OSError, SyntaxError, ValueError):
        return frozenset()
    return frozenset(name for node in tree.body for name in bound_names(node))


def _process_as_files(
    input_file: Path, tree: ast.Module, output_base: Path, input_root: Path, taken: TakenNames | None
) -> None:
    """Explode a parsed file next to its original position, or copy it when nothing can move."""
    if taken is None:
        taken = reserve_output_names(find_python_files(input_root), input_root, output_base)
    main_path = output_base / input_file.relative_to(input_root)
    # `my-script.py` cannot be a module name, so neither can `my-script_helper.py`.
    can_have_siblings = input_file.stem.isidentifier() and not _is_kept_whole(input_file)
    if not can_have_siblings or not _explode(
        tree,
        main_path,
        input_file.stem,
        taken.setdefault(main_path.parent, set()),
        package_names=_names_in_package(input_file.parent),
        level=0 if _is_top_level(input_file, input_root, tree) else 1,
    ):
        _copy(input_file, main_path)


def _explode(
    tree: ast.Module,
    main_path: Path,
    base_name: str,
    existing_files: set[str],
    *,
    package_names: frozenset[str] = frozenset(),
    level: int = 1,
) -> bool:
    """Write the exploded version of a module.

    Args:
        tree: Parsed module
        main_path: Where the remaining original module goes; the other files join it
        base_name: Prefix for the other files, or "" for none
        existing_files: Lowercase file names already used in that directory; updated in place
        package_names: Names bound in the `__init__.py` of that directory
        level: 1 for relative imports between the files, 0 for absolute ones

    Returns:
        False, without writing anything, when no definition can be extracted
    """
    plan = plan_module(tree)
    if not plan.definitions:
        logger.debug(f"Nothing to extract for {main_path}")
        return False

    # Importing a submodule sets it as an attribute of its package. A file `console.py`
    # would therefore replace a variable `console` that lives in `__init__.py`, and
    # `list.py` would hide the builtin there.
    # `helper.py` may still define `helper`, which replaces the submodule right away.
    is_package = main_path.name == PACKAGE_INIT
    hidden_names = plan.bound | BUILTIN_NAMES if is_package else package_names

    common_module = ""
    if plan.shared:
        common_file = generate_filename(base_name, COMMON_NAME, existing_files, hidden_names)
        common_module = Path(common_file).stem
        _write_common_module(main_path.with_name(common_file), plan, _original_name(main_path, level))

    modules: dict[str, str] = {}
    for definition in plan.definitions:
        name = definition.name
        avoid = hidden_names - {name} if is_package else hidden_names
        modules[name] = Path(generate_filename(base_name, name, existing_files, avoid)).stem

    for definition in plan.definitions:
        used = analyze_name_usage(definition) - {definition.name}
        body: list[ast.stmt] = [*plan.future_imports, *filter_imports_for_names(plan.imports, used)]
        if shared_names := sorted(used & plan.shared_names):
            body.append(create_import_statement(common_module, *shared_names, level=level))
        body.extend(create_import_statement(modules[name], name, level=level) for name in sorted(used & modules.keys()))
        _write_module(main_path.with_name(f"{modules[definition.name]}.py"), [*body, definition])

    _write_module(main_path, _remaining_body(tree, plan, modules, common_module, level))
    logger.debug(f"Extracted {len(modules)} definitions into {main_path.parent}")
    return True


def _remaining_body(
    tree: ast.Module, plan: ModulePlan, modules: dict[str, str], common_module: str, level: int
) -> list[ast.stmt]:
    """Replace moved statements by imports, keeping the order of the rest."""
    body: list[ast.stmt] = []
    is_common_imported = False
    for node in tree.body:
        if node in plan.definitions:
            name = next(iter(bound_names(node)))
            body.append(create_import_statement(modules[name], name, level=level))
            continue
        if node not in plan.shared:
            body.append(node)
            continue
        if not is_common_imported:
            body.append(create_import_statement(common_module, *sorted(plan.shared_names), level=level))
            is_common_imported = True
        if isinstance(node, ast.AnnAssign):
            # `X: int` without a value keeps the entry in the module's `__annotations__`.
            body.append(ast.AnnAssign(target=node.target, annotation=node.annotation, value=None, simple=node.simple))
    return body


def _original_name(main_path: Path, level: int) -> ast.expr:
    """Build an expression that gives, in a sibling file, the `__name__` of the original module."""
    if level == 0:
        return ast.Constant(main_path.stem)
    is_package = main_path.name == PACKAGE_INIT
    source = "__package__" if is_package else f"f'{{__package__}}.{main_path.stem}'"
    return ast.parse(source, mode="eval").body


class _ModuleNameReplacer(ast.NodeTransformer):
    """Replace `__name__`, the one allowed name that means something else in a new file."""

    def __init__(self, replacement: ast.expr) -> None:
        """Store the expression to use instead."""
        self.replacement = replacement

    def visit_Name(self, node: ast.Name) -> ast.expr:
        """Swap `__name__` and keep all other names."""
        return self.replacement if node.id == MODULE_NAME else node


def _write_common_module(path: Path, plan: ModulePlan, original_name: ast.expr) -> None:
    """Write the module that holds the variables used by extracted definitions."""
    used = {name for node in plan.shared for name in analyze_name_usage(node)}
    imports = filter_imports_for_names(plan.imports, used)
    replacer = _ModuleNameReplacer(original_name)
    docstring = ast.Expr(ast.Constant(COMMON_DOCSTRING))
    _write_module(path, [docstring, *plan.future_imports, *imports, *map(replacer.visit, plan.shared)])


def _write_module(path: Path, body: list[ast.stmt]) -> None:
    """Generate source code for a list of statements and write it as UTF-8."""
    code = ast.unparse(ast.Module(body=body, type_ignores=[]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{code}\n", encoding="utf-8")
    logger.debug(f"Wrote {path}")


def _copy(source: Path, target: Path) -> None:
    """Copy a file unchanged, so comments, encoding and permissions survive."""
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, target)
    logger.debug(f"Copied {source} to {target}")
