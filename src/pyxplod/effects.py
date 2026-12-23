# this_file: src/pyxplod/effects.py
"""Tell whether executing a statement can run arbitrary code.

Such statements must keep their order: a decorator may register something, and a
call may read what an earlier statement has set. All others, such as a plain
function definition or `X = 1`, can run at any time. When in doubt, the answer is
yes, which only means that `planner` moves less.
"""

import ast
import builtins

BUILTIN_NAMES = frozenset(dir(builtins))

# Decorators without side effects, by last name: `abc.abstractmethod`, `name.setter`.
PURE_DECORATORS = frozenset(
    {"abstractmethod", "classmethod", "dataclass", "deleter", "getter", "property", "setter", "staticmethod"}
)

CONSTANT_NODES = (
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


def runs_code(node: ast.stmt) -> bool:
    """Tell whether a module- or class-level statement does more than bind a fixed value.

    Imports count as passive here; `planner` treats those in unusual places separately.
    """
    match node:
        case ast.Pass() | ast.Import() | ast.ImportFrom() | ast.Expr(value=ast.Constant()):
            return False
        case ast.Assign(targets=targets, value=value):
            return not (all(isinstance(target, ast.Name) for target in targets) and _is_constant(value))
        case ast.AnnAssign(target=ast.Name(), value=value):
            return value is not None and not _is_constant(value)
        case ast.FunctionDef() | ast.AsyncFunctionDef():
            defaults = [*node.args.defaults, *(default for default in node.args.kw_defaults if default)]
            # Reading a plain name is safe: `planner` only moves names that are bound once.
            return not (
                all(map(_is_pure_decorator, node.decorator_list))
                and all(isinstance(default, ast.Name) or _is_constant(default) for default in defaults)
            )
        case ast.ClassDef():
            # Other base classes may define `__init_subclass__` or have a metaclass.
            has_plain_bases = all(isinstance(base, ast.Name) and base.id in BUILTIN_NAMES for base in node.bases)
            return (
                bool(node.keywords)
                or not has_plain_bases
                or not all(map(_is_pure_decorator, node.decorator_list))
                or any(map(runs_code, node.body))
            )
        case _:
            return True


def _is_constant(node: ast.expr) -> bool:
    """Tell whether a value is built from literals only."""
    return all(isinstance(child, CONSTANT_NODES) for child in ast.walk(node))


def _is_pure_decorator(node: ast.expr) -> bool:
    """Recognise the decorators in `PURE_DECORATORS`, also with constant arguments."""
    if isinstance(node, ast.Call):
        arguments = [*node.args, *(keyword.value for keyword in node.keywords)]
        return all(map(_is_constant, arguments)) and _is_pure_decorator(node.func)
    if isinstance(node, ast.Attribute):
        return node.attr in PURE_DECORATORS
    return isinstance(node, ast.Name) and node.id in PURE_DECORATORS
