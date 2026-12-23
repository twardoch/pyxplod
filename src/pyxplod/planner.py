# this_file: src/pyxplod/planner.py
"""Decide which parts of a module can move to other files without changing behaviour.

`plan_module` is the only entry point; `processors` turns its result into files.
The rule is conservative: whatever cannot be moved safely stays in the original
module, in its original position. A definition stays when it

- needs a name that itself stays (a rebound global, a name set in `try`/`if`, ...),
- is part of a circular dependency, which would become a circular import,
- uses `global`, or inspects its own module (`__name__`, `globals()`, ...).
"""

import ast
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto

from pyxplod.ast_utils import (
    Definition,
    ImportStatement,
    analyze_name_usage,
    bound_names,
    extract_imports,
    is_future_import,
)

# Names whose meaning depends on the module that the code lives in.
MODULE_NAME = "__name__"
MODULE_FILE = "__file__"
MODULE_SENSITIVE_NAMES = frozenset(
    {MODULE_NAME, MODULE_FILE, "__doc__", "__loader__", "__package__", "__path__", "__spec__"}
    | {"eval", "exec", "globals"}
)

# Nodes allowed in a value that evaluates the same at any time.
LITERAL_NODES = (
    ast.Constant,
    ast.Tuple,
    ast.List,
    ast.Set,
    ast.Dict,
    ast.UnaryOp,
    ast.BinOp,
    ast.unaryop,
    ast.operator,
    ast.expr_context,
)


class Kind(Enum):
    """How a movable name is bound."""

    IMPORT = auto()
    VARIABLE = auto()
    DEFINITION = auto()


@dataclass(frozen=True)
class Symbol:
    """A module-level name that other files may import.

    `segment` counts the executable statements (calls, loops, ...) before it that
    stay in the original module. Code must not be pulled forward across those.
    """

    kind: Kind
    node: ast.stmt
    segment: int


@dataclass(frozen=True)
class ModulePlan:
    """What moves where. Everything not listed stays in the original module."""

    bound: frozenset[str]
    future_imports: list[ImportStatement] = field(default_factory=list)
    imports: list[ImportStatement] = field(default_factory=list)
    shared: list[ast.Assign | ast.AnnAssign] = field(default_factory=list)
    shared_names: frozenset[str] = frozenset()
    definitions: list[Definition] = field(default_factory=list)


def plan_module(tree: ast.Module) -> ModulePlan:
    """Plan the explosion of one parsed module."""
    binders: defaultdict[str, list[ast.stmt]] = defaultdict(list)
    for statement in tree.body:
        for name in bound_names(statement):
            binders[name].append(statement)

    symbols = _movable_symbols(tree, binders)
    dependencies = {
        name: (analyze_name_usage(symbol.node) & binders.keys()) - {name}
        for name, symbol in symbols.items()
        if symbol.kind is not Kind.IMPORT
    }
    extracted = _extractable_definitions(symbols, dependencies)
    shared = _needed_variables(extracted, symbols, dependencies)

    imports = extract_imports(tree)
    return ModulePlan(
        bound=frozenset(binders),
        future_imports=[node for node in imports if is_future_import(node)],
        imports=[node for node in imports if not is_future_import(node)],
        shared=[node for node in tree.body if isinstance(node, ast.Assign | ast.AnnAssign) and node in shared],
        shared_names=frozenset(name for name, symbol in symbols.items() if symbol.node in shared),
        definitions=[node for node in tree.body if isinstance(node, Definition) and node.name in extracted],
    )


def _is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def _stable_names(tree: ast.Module, binders: dict[str, list[ast.stmt]]) -> set[str]:
    """Return names that keep one value, so importing them elsewhere is safe."""
    declared_global = {name for node in ast.walk(tree) if isinstance(node, ast.Global) for name in node.names}

    def is_stable(name: str, statements: list[ast.stmt]) -> bool:
        # `import os` next to `import os.path` binds the same module twice.
        same_import = all(isinstance(node, ast.Import) for node in statements)
        return name not in declared_global and not _is_dunder(name) and (len(statements) == 1 or same_import)

    return {name for name, statements in binders.items() if is_stable(name, statements)}


def _movable_symbols(tree: ast.Module, binders: dict[str, list[ast.stmt]]) -> dict[str, Symbol]:
    """Find the names that could be imported from another file, ignoring dependencies between definitions."""
    stable = _stable_names(tree, binders)
    symbols: dict[str, Symbol] = {}
    segment = 0
    started = False  # Something before this point may move.
    seen_definition = False

    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            # A late import often breaks an import cycle, so it must not run earlier.
            if not (seen_definition or segment):
                symbols |= {name: Symbol(Kind.IMPORT, node, segment) for name in bound_names(node) & stable}
        elif isinstance(node, Definition):
            started = seen_definition = True
            if node.name in stable and not _depends_on_module(node):
                symbols[node.name] = Symbol(Kind.DEFINITION, node, segment)
        elif isinstance(node, ast.Assign | ast.AnnAssign) and _is_shareable(node, stable, binders, symbols, segment):
            started = True
            symbols |= {name: Symbol(Kind.VARIABLE, node, segment) for name in bound_names(node)}
        elif started and not _is_inert(node):
            segment += 1
    return symbols


def _depends_on_module(node: Definition) -> bool:
    """Tell whether a definition writes to, or inspects, the module it lives in."""
    return bool(analyze_name_usage(node) & MODULE_SENSITIVE_NAMES) or any(
        isinstance(child, ast.Global) for child in ast.walk(node)
    )


def _is_inert(node: ast.stmt) -> bool:
    """Tell whether a statement has no effect (`pass`, a docstring)."""
    return isinstance(node, ast.Pass) or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))


def _is_shareable(
    node: ast.Assign | ast.AnnAssign,
    stable: set[str],
    binders: dict[str, list[ast.stmt]],
    symbols: dict[str, Symbol],
    segment: int,
) -> bool:
    """Tell whether an assignment can run in the shared module instead.

    `__name__` is allowed, because `processors` replaces it with the original
    module name. That keeps `logging.getLogger(__name__)` working.
    """
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    if node.value is None or not all(isinstance(target, ast.Name) and target.id in stable for target in targets):
        return False
    if bound_names(node) != {target.id for target in targets if isinstance(target, ast.Name)}:
        return False  # A walrus in the value binds more names.
    if segment and not all(isinstance(child, LITERAL_NODES) for child in ast.walk(node.value)):
        return False

    used = analyze_name_usage(node) - bound_names(node)
    if used & (MODULE_SENSITIVE_NAMES - {MODULE_NAME}):
        return False
    return all(name in symbols and symbols[name].kind is not Kind.DEFINITION for name in used & binders.keys())


def _runs_code_when_defined(node: ast.stmt) -> bool:
    """Tell whether creating a definition can have effects: class bodies, decorators, defaults."""
    if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return True
    return bool(node.decorator_list or node.args.defaults or any(node.args.kw_defaults))


def _extractable_definitions(symbols: dict[str, Symbol], dependencies: dict[str, set[str]]) -> set[str]:
    """Drop definitions with unmovable or circular dependencies until none are left."""
    extracted = {name for name, symbol in symbols.items() if symbol.kind is Kind.DEFINITION}

    def is_available(name: str, user: Symbol) -> bool:
        symbol = symbols.get(name)
        if symbol is None:
            return False
        if symbol.kind is not Kind.DEFINITION:
            return True
        is_early_enough = symbol.segment <= user.segment or not _runs_code_when_defined(symbol.node)
        return name in extracted and is_early_enough

    def is_stuck(name: str) -> bool:
        if not all(is_available(used, symbols[name]) for used in dependencies[name]):
            return True
        return name in _reachable(dependencies[name], dependencies)

    while stuck := {name for name in extracted if is_stuck(name)}:
        extracted -= stuck
    return extracted


def _reachable(start: set[str], dependencies: dict[str, set[str]]) -> set[str]:
    """Return every name reachable from `start` by following dependencies."""
    found: set[str] = set()
    pending = list(start)
    while pending:
        name = pending.pop()
        if name not in found:
            found.add(name)
            pending.extend(dependencies.get(name, ()))
    return found


def _needed_variables(
    extracted: set[str], symbols: dict[str, Symbol], dependencies: dict[str, set[str]]
) -> set[ast.stmt]:
    """Return the assignments that extracted definitions need, directly or through other variables."""
    reachable = _reachable(extracted, dependencies)
    return {symbol.node for name, symbol in symbols.items() if symbol.kind is Kind.VARIABLE and name in reachable}
