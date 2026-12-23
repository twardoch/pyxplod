# this_file: src/pyxplod/planner.py
"""Decide which parts of a module can move to other files without changing behaviour.

`plan_module` is the only entry point; `processors` turns its result into files.
The rule is conservative: whatever cannot be moved safely stays in the original
module, in its original position. A definition stays when it

- needs a name that itself stays (a rebound global, a name set in `try`/`if`, ...),
- is part of a circular dependency, which would become a circular import,
- uses `global`, or inspects its own module (`__name__`, `globals()`, ...),
- would make later code run too early, because importing it loads what it needs.
"""

import ast
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from itertools import accumulate
from typing import TypeAlias

from pyxplod.ast_utils import (
    STAR,
    Definition,
    ImportStatement,
    analyze_name_usage,
    bound_names,
    extract_imports,
    is_future_import,
)
from pyxplod.effects import BUILTIN_NAMES, runs_code

# Names whose meaning depends on the module that the code lives in.
MODULE_NAME = "__name__"
MODULE_LOCATION_NAMES = frozenset({"__file__", "__loader__", "__package__", "__path__", "__spec__"})
MODULE_SENSITIVE_NAMES = MODULE_LOCATION_NAMES | {MODULE_NAME, "__doc__", "eval", "exec", "globals"}

Binders: TypeAlias = dict[str, list[ast.stmt]]
Dependencies: TypeAlias = dict[str, set[str]]


class Kind(Enum):
    """How a movable name is bound."""

    IMPORT = auto()
    VARIABLE = auto()
    DEFINITION = auto()


@dataclass(frozen=True)
class Symbol:
    """A module-level name that other files may import, and the position of its statement."""

    kind: Kind
    node: ast.stmt
    index: int


@dataclass(frozen=True)
class ModulePlan:
    """What moves where. Everything not listed stays in the original module.

    `imports` are those that other files may repeat, so it leaves out late ones.
    """

    bound: frozenset[str]
    future_imports: list[ImportStatement] = field(default_factory=list)
    imports: list[ImportStatement] = field(default_factory=list)
    shared: list[ast.Assign | ast.AnnAssign] = field(default_factory=list)
    shared_names: frozenset[str] = frozenset()
    definitions: list[Definition] = field(default_factory=list)


def plan_module(tree: ast.Module) -> ModulePlan:
    """Plan the explosion of one parsed module."""
    binders: Binders = defaultdict(list)
    for statement in tree.body:
        for name in bound_names(statement):
            binders[name].append(statement)

    symbols, is_active = _movable_symbols(tree, binders)
    dependencies = {
        name: _used_module_names(symbol.node, binders) - {name}
        for name, symbol in symbols.items()
        if symbol.kind is not Kind.IMPORT
    }
    extracted = _extractable_definitions(symbols, dependencies, is_active)
    shared = _needed_variables(extracted, symbols, dependencies)

    late_imports = [node for node, active in zip(tree.body, is_active, strict=True) if active]
    imports = [node for node in extract_imports(tree) if node not in late_imports]
    return ModulePlan(
        bound=frozenset(binders),
        future_imports=[node for node in imports if is_future_import(node)],
        imports=[node for node in imports if not is_future_import(node)],
        shared=[node for node in tree.body if isinstance(node, ast.Assign | ast.AnnAssign) and node in shared],
        shared_names=frozenset(name for name, symbol in symbols.items() if symbol.node in shared),
        definitions=[node for node in tree.body if isinstance(node, Definition) and node.name in extracted],
    )


def _used_module_names(node: ast.AST, binders: Binders) -> set[str]:
    """Return the module-level names a node uses, with `*` for "maybe from a star import"."""
    used = analyze_name_usage(node)
    known = used & binders.keys()
    if STAR in binders and used - known - BUILTIN_NAMES:
        known.add(STAR)
    return known


def _is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def _stable_names(tree: ast.Module, binders: Binders) -> set[str]:
    """Return names that keep one value, so importing them elsewhere is safe."""
    declared_global = {name for node in ast.walk(tree) if isinstance(node, ast.Global) for name in node.names}

    def is_stable(name: str, statements: list[ast.stmt]) -> bool:
        # `import os` next to `import os.path` binds the same module twice.
        same_import = all(isinstance(node, ast.Import) for node in statements)
        return name not in declared_global and not _is_dunder(name) and (len(statements) == 1 or same_import)

    return {name for name, statements in binders.items() if is_stable(name, statements)} - {STAR}


def _movable_symbols(tree: ast.Module, binders: Binders) -> tuple[dict[str, Symbol], list[bool]]:
    """Find the names that other files could import, ignoring dependencies between definitions.

    Returns:
        The symbols by name, and for each statement whether it runs code
    """
    stable = _stable_names(tree, binders)
    symbols: dict[str, Symbol] = {}
    is_active: list[bool] = []
    has_safe_star_imports = True
    started = False  # Something before this point may move.
    # Shared variables run together, when the first of them is needed. After a statement
    # that runs code and stays, only constants may still join them.
    is_shared_part_closed = False
    seen_definition = seen_active_variable = False

    for index, node in enumerate(tree.body):
        active = runs_code(node)
        names = bound_names(node)
        if isinstance(node, ast.Import | ast.ImportFrom):
            # A late import often breaks an import cycle, or relies on the code before it.
            active = seen_definition or is_shared_part_closed or seen_active_variable
            is_shared_part_closed |= active
            if not active:
                symbols |= {name: Symbol(Kind.IMPORT, node, index) for name in names & (stable | {STAR})}
            elif STAR in names:
                has_safe_star_imports = False
        elif isinstance(node, Definition):
            started = seen_definition = True
            is_shared_part_closed |= active
            if node.name in stable and not _depends_on_module(node):
                symbols[node.name] = Symbol(Kind.DEFINITION, node, index)
        elif (
            isinstance(node, ast.Assign | ast.AnnAssign)
            and not (active and is_shared_part_closed)
            and _is_shareable(node, stable, binders, symbols)
        ):
            started = True
            seen_active_variable |= active
            symbols |= {name: Symbol(Kind.VARIABLE, node, index) for name in names}
        else:
            is_shared_part_closed |= started and active
            has_safe_star_imports &= STAR not in names  # `try: from .fast import *`
        is_active.append(active)

    if not has_safe_star_imports:
        symbols.pop(STAR, None)
    return symbols, is_active


def _depends_on_module(node: Definition) -> bool:
    """Tell whether a definition writes to, or inspects, the module it lives in."""
    return bool(analyze_name_usage(node) & MODULE_SENSITIVE_NAMES) or any(
        isinstance(child, ast.Global) for child in ast.walk(node)
    )


def _is_shareable(
    node: ast.Assign | ast.AnnAssign, stable: set[str], binders: Binders, symbols: dict[str, Symbol]
) -> bool:
    """Tell whether an assignment uses and binds only names that the shared module can have.

    `__name__` is allowed, because `processors` replaces it with the original
    module name. That keeps `logging.getLogger(__name__)` working.
    """
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    if node.value is None or not all(isinstance(target, ast.Name) and target.id in stable for target in targets):
        return False
    if bound_names(node) != {target.id for target in targets if isinstance(target, ast.Name)}:
        return False  # A walrus in the value binds more names.
    if analyze_name_usage(node) & (MODULE_SENSITIVE_NAMES - {MODULE_NAME}):
        return False
    used = _used_module_names(node, binders) - bound_names(node)
    return all(name in symbols and symbols[name].kind is not Kind.DEFINITION for name in used)


def _extractable_definitions(symbols: dict[str, Symbol], dependencies: Dependencies, is_active: list[bool]) -> set[str]:
    """Drop definitions that cannot move until all others can."""
    extracted = {name for name, symbol in symbols.items() if symbol.kind is Kind.DEFINITION}
    active_before = [0, *accumulate(is_active)]

    def is_available(name: str) -> bool:
        return name in symbols and (symbols[name].kind is not Kind.DEFINITION or name in extracted)

    def is_loaded_too_early(name: str, user_index: int) -> bool:
        # Loading the user loads this definition as well, ahead of the code between them.
        symbol = symbols.get(name)
        if symbol is None or symbol.kind is not Kind.DEFINITION or symbol.index <= user_index:
            return False
        return is_active[symbol.index] and active_before[symbol.index] > active_before[user_index]

    def is_stuck(name: str) -> bool:
        reachable = _reachable(dependencies[name], dependencies)
        return (
            name in reachable
            or not all(map(is_available, dependencies[name]))
            or any(is_loaded_too_early(used, symbols[name].index) for used in reachable)
        )

    while stuck := {name for name in extracted if is_stuck(name)}:
        extracted -= stuck
    return extracted


def _reachable(start: set[str], dependencies: Dependencies) -> set[str]:
    """Return `start` and every name reachable from it by following dependencies."""
    found: set[str] = set()
    pending = list(start)
    while pending:
        name = pending.pop()
        if name not in found:
            found.add(name)
            pending.extend(dependencies.get(name, ()))
    return found


def _needed_variables(extracted: set[str], symbols: dict[str, Symbol], dependencies: Dependencies) -> set[ast.stmt]:
    """Return the assignments to move: those that extracted definitions need, and what must precede them."""
    variables = {name: symbol for name, symbol in symbols.items() if symbol.kind is Kind.VARIABLE}
    needed = _reachable(extracted, dependencies) & variables.keys()
    # In `NAME = data.pop("name"); REST = list(data)`, REST cannot move without NAME.
    last_active = max((variables[name].index for name in needed if runs_code(variables[name].node)), default=-1)
    preceding = {name for name, symbol in variables.items() if symbol.index < last_active and runs_code(symbol.node)}
    return {variables[name].node for name in _reachable(needed | preceding, dependencies) & variables.keys()}
