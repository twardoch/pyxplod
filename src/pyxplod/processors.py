# this_file: src/pyxplod/processors.py
"""Write exploded modules, using the plan from `planner`.

Both methods share `_explode` and differ only in where the files go:

- `files`: `mod.py` + `mod_my_class.py` + `mod_common.py`
- `dirs`: `mod/__init__.py` + `mod/my_class.py` + `mod/common.py`

Moved code is replaced, in place, by an import. The order of everything else in
the original module stays the same.
"""

import ast
from collections.abc import Collection
from pathlib import Path

from loguru import logger

from pyxplod.ast_utils import (
    ImportStatement,
    analyze_name_usage,
    bound_names,
    create_import_statement,
    deepen_relative_imports,
    filter_imports_for_names,
)
from pyxplod.file_utils import TakenNames, find_python_files, generate_filename, reserve_output_names
from pyxplod.planner import MODULE_FILE, MODULE_NAME, ModulePlan, plan_module

COMMON_NAME = "common"
COMMON_DOCSTRING = "Variables shared across the exploded modules."
PACKAGE_INIT = "__init__.py"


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
    if _must_stay_a_file(input_file, tree):
        logger.debug(f"Using the files method for {input_file}")
        _process_as_files(input_file, tree, output_base, input_root, taken)
        return True

    package = output_base / input_file.relative_to(input_root).with_suffix("")
    has_relative_imports = deepen_relative_imports(tree)
    if not _explode(tree, package / PACKAGE_INIT, "", {PACKAGE_INIT}):
        if has_relative_imports:
            _write_module(package / PACKAGE_INIT, tree.body)
        else:
            _copy(input_file, package / PACKAGE_INIT)
    return True


def _parse(input_file: Path) -> ast.Module | None:
    """Parse a file, or log why that failed and return None."""
    logger.debug(f"Processing: {input_file}")
    try:
        # Bytes, not text: ast then honours a BOM or a PEP 263 encoding comment.
        return ast.parse(input_file.read_bytes(), filename=str(input_file))
    except (SyntaxError, ValueError) as error:
        logger.error(f"Syntax error in {input_file}: {error}")
    except OSError as error:
        logger.error(f"Error reading {input_file}: {error}")
    return None


def _must_stay_a_file(input_file: Path, tree: ast.Module) -> bool:
    """Tell whether turning a module into a package would change its meaning.

    That is so for `__init__.py`, `__main__.py` and the like, for a module next to
    a package of the same name, and for code that uses `__file__`.
    """
    is_special = input_file.stem.startswith("__") and input_file.stem.endswith("__")
    return is_special or input_file.with_suffix("").is_dir() or MODULE_FILE in analyze_name_usage(tree)


def _process_as_files(
    input_file: Path, tree: ast.Module, output_base: Path, input_root: Path, taken: TakenNames | None
) -> None:
    """Explode a parsed file next to its original position, or copy it when nothing can move."""
    if taken is None:
        taken = reserve_output_names(find_python_files(input_root), input_root, output_base)
    main_path = output_base / input_file.relative_to(input_root)
    existing_files = taken.setdefault(main_path.parent, set())
    # `my-script.py` cannot be a module name, so neither can `my-script_helper.py`.
    if not (input_file.stem.isidentifier() and _explode(tree, main_path, input_file.stem, existing_files)):
        _copy(input_file, main_path)


def _explode(tree: ast.Module, main_path: Path, base_name: str, existing_files: set[str]) -> bool:
    """Write the exploded version of a module.

    Args:
        tree: Parsed module
        main_path: Where the remaining original module goes; the other files join it
        base_name: Prefix for the other files, or "" for none
        existing_files: Lowercase file names already used in that directory; updated in place

    Returns:
        False, without writing anything, when no definition can be extracted
    """
    plan = plan_module(tree)
    if not plan.definitions:
        logger.debug(f"Nothing to extract for {main_path}")
        return False

    # Importing a submodule sets it as an attribute of its package. A file `console.py`
    # would therefore replace a variable `console` that lives in `__init__.py`.
    package_names = plan.bound if main_path.name == PACKAGE_INIT else frozenset()

    common_module = ""
    if plan.shared:
        common_file = generate_filename(base_name, COMMON_NAME, existing_files, package_names)
        common_module = Path(common_file).stem
        _write_common_module(main_path.with_name(common_file), plan, main_path)

    modules: dict[str, str] = {}
    for definition in plan.definitions:
        name = definition.name
        filename = generate_filename(base_name, name, existing_files, package_names - {name})
        modules[name] = Path(filename).stem

    for definition in plan.definitions:
        used = analyze_name_usage(definition) - {definition.name}
        body: list[ast.stmt] = [*plan.future_imports, *filter_imports_for_names(plan.imports, used)]
        if shared_names := sorted(used & plan.shared_names):
            body.append(create_import_statement(common_module, *shared_names))
        body.extend(create_import_statement(modules[name], name) for name in sorted(used & modules.keys()))
        _write_module(main_path.with_name(f"{modules[definition.name]}.py"), [*body, definition])

    _write_module(main_path, _remaining_body(tree, plan, modules, common_module))
    logger.debug(f"Extracted {len(modules)} definitions into {main_path.parent}")
    return True


def _remaining_body(tree: ast.Module, plan: ModulePlan, modules: dict[str, str], common_module: str) -> list[ast.stmt]:
    """Replace moved statements by imports, keeping the order of the rest."""
    body: list[ast.stmt] = []
    is_common_imported = False
    for node in tree.body:
        if node in plan.definitions:
            name = next(iter(bound_names(node)))
            body.append(create_import_statement(modules[name], name))
        elif node not in plan.shared:
            body.append(node)
        elif not is_common_imported:
            body.append(create_import_statement(common_module, *sorted(plan.shared_names)))
            is_common_imported = True
    return body


class _ModuleNameReplacer(ast.NodeTransformer):
    """Replace `__name__` by an expression for the original module's name."""

    def __init__(self, main_path: Path) -> None:
        """Build the expression from the package, which the new file shares with the original."""
        is_package = main_path.name == PACKAGE_INIT
        source = "__package__" if is_package else f"f'{{__package__}}.{main_path.stem}'"
        self.replacement = ast.parse(source, mode="eval").body

    def visit_Name(self, node: ast.Name) -> ast.expr:
        """Swap the one name that means something else in the new file."""
        return self.replacement if node.id == MODULE_NAME else node


def _write_common_module(path: Path, plan: ModulePlan, main_path: Path) -> None:
    """Write the module that holds the variables used by extracted definitions."""
    used: Collection[str] = {name for node in plan.shared for name in analyze_name_usage(node)}
    imports: list[ImportStatement] = filter_imports_for_names(plan.imports, used)
    replacer = _ModuleNameReplacer(main_path)
    docstring = ast.Expr(ast.Constant(COMMON_DOCSTRING))
    _write_module(path, [docstring, *plan.future_imports, *imports, *map(replacer.visit, plan.shared)])


def _write_module(path: Path, body: list[ast.stmt]) -> None:
    """Generate source code for a list of statements and write it as UTF-8."""
    code = ast.unparse(ast.Module(body=body, type_ignores=[]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{code}\n", encoding="utf-8")
    logger.debug(f"Wrote {path}")


def _copy(source: Path, target: Path) -> None:
    """Copy a file unchanged, byte for byte, so comments and encoding survive."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    logger.debug(f"Copied {source} to {target}")
