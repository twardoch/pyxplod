# this_file: src/pyxplod/ast_utils.py
"""Pure AST helpers: what a statement binds, what it uses, and how to build imports.

Nothing here touches the file system. `planner` uses these helpers to decide what
can move, and `processors` uses them to build the generated modules.
"""

import ast
from collections.abc import Collection, Iterable, Iterator
from typing import TypeAlias

Definition: TypeAlias = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
ImportStatement: TypeAlias = ast.Import | ast.ImportFrom

STAR = "*"
MODULE_NAME = "__name__"
LOGGER_FACTORIES = frozenset({"getLogger", "get_logger"})


def extract_imports(tree: ast.Module) -> list[ImportStatement]:
    """Return the module-level import statements in source order."""
    return [node for node in tree.body if isinstance(node, ast.Import | ast.ImportFrom)]


def is_future_import(node: ast.stmt) -> bool:
    """Tell whether a statement is `from __future__ import ...`."""
    return isinstance(node, ast.ImportFrom) and node.module == "__future__"


def find_definitions(tree: ast.Module) -> list[Definition]:
    """Return the module-level classes and (async) functions in source order."""
    return [node for node in tree.body if isinstance(node, Definition)]


def _annotations(node: ast.AST) -> Iterator[ast.expr]:
    """Yield every annotation expression inside a node."""
    for child in ast.walk(node):
        match child:
            case ast.arg(annotation=ast.expr() as annotation) | ast.AnnAssign(annotation=annotation):
                yield annotation
            case ast.FunctionDef(returns=ast.expr() as returns) | ast.AsyncFunctionDef(returns=ast.expr() as returns):
                yield returns


def _quoted_annotation_names(node: ast.AST) -> set[str]:
    """Return names used in quoted annotations such as `def f(x: "Path")`.

    They are plain strings to Python, but `typing.get_type_hints` and type
    checkers resolve them in the module's namespace.
    """
    names: set[str] = set()
    for annotation in _annotations(node):
        for child in ast.walk(annotation):
            if not (isinstance(child, ast.Constant) and isinstance(child.value, str)):
                continue
            try:
                parsed = ast.parse(child.value, mode="eval")
            except (SyntaxError, ValueError):
                continue  # e.g. Literal["not code"]
            names.update(name.id for name in ast.walk(parsed) if isinstance(name, ast.Name))
    return names


def analyze_name_usage(node: ast.AST) -> set[str]:
    """Return every name a node mentions, including decorators and quoted annotations.

    Local variables are included too. Over-reporting is deliberate: a surplus
    name costs at most an unneeded import, a missed one is a NameError.
    """
    names = {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}
    return names | _quoted_annotation_names(node)


def uses_module_name(node: ast.AST) -> bool:
    """Tell whether code uses `__name__` for anything but naming a logger."""
    logger_names = {
        id(argument)
        for child in ast.walk(node)
        if isinstance(child, ast.Call) and ast.unparse(child.func).split(".")[-1] in LOGGER_FACTORIES
        for argument in child.args
    }
    return any(
        isinstance(child, ast.Name) and child.id == MODULE_NAME and id(child) not in logger_names
        for child in ast.walk(node)
    )


class _BindingCollector(ast.NodeVisitor):
    """Collect the names a statement binds in the module scope.

    Bodies of functions, classes, lambdas and comprehensions are separate
    scopes, so only their names (or walrus targets) reach the module.
    """

    def __init__(self) -> None:
        """Start with no bound names."""
        self.names: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        """Record assignment, loop, `with` and `del` targets."""
        if not isinstance(node.ctx, ast.Load):
            self.names.add(node.id)

    def _visit_definition(self, node: Definition) -> None:
        self.names.add(node.name)

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _visit_definition

    def visit_Lambda(self, node: ast.Lambda) -> None:
        """Skip lambdas: they cannot bind module names."""

    def _visit_comprehension(self, node: ast.expr) -> None:
        # Loop variables stay inside, but a walrus binds in the enclosing scope.
        for child in ast.walk(node):
            if isinstance(child, ast.NamedExpr):
                self.names.add(child.target.id)

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _visit_comprehension

    def visit_alias(self, node: ast.alias) -> None:
        """Record imported names; `import a.b` binds `a`."""
        self.names.add(imported_name(node))

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        """Record `except ... as name`."""
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def _visit_capture(self, node: ast.MatchAs | ast.MatchStar) -> None:
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    visit_MatchAs = visit_MatchStar = _visit_capture

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        """Record `case {**rest}`."""
        if node.rest:
            self.names.add(node.rest)
        self.generic_visit(node)


def bound_names(node: ast.stmt) -> set[str]:
    """Return the module-level names a statement binds, rebinds or deletes."""
    collector = _BindingCollector()
    collector.visit(node)
    return collector.names


def imported_name(alias: ast.alias) -> str:
    """Return the name an import alias binds (`a` for `import a.b`)."""
    return alias.asname or alias.name.split(".")[0]


def filter_imports_for_names(imports: Iterable[ImportStatement], used_names: Collection[str]) -> list[ImportStatement]:
    """Reduce imports to the aliases that `used_names` needs.

    Star imports are always kept, because what they provide is unknown.
    """
    needed: list[ImportStatement] = []
    for statement in imports:
        aliases = [alias for alias in statement.names if alias.name == STAR or imported_name(alias) in used_names]
        if not aliases:
            continue
        if isinstance(statement, ast.Import):
            needed.append(ast.Import(names=aliases))
        else:
            needed.append(ast.ImportFrom(module=statement.module, names=aliases, level=statement.level))
    return needed


def create_import_statement(module: str, *names: str, level: int = 1) -> ast.ImportFrom:
    """Build `from .module import name, ...` for a sibling module, or an absolute import with level 0."""
    return ast.ImportFrom(module=module, names=[ast.alias(name=name) for name in names], level=level)


def deepen_relative_imports(tree: ast.Module) -> bool:
    """Add one level to every relative import, in place, and report any change.

    The `dirs` method turns `pkg/mod.py` into `pkg/mod/__init__.py`. The code then
    sits one package deeper, so `from .x` must become `from ..x`.
    """
    relative = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level]
    for node in relative:
        node.level += 1
    return bool(relative)
