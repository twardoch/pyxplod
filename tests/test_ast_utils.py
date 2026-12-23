# this_file: tests/test_ast_utils.py
"""Tests for the pure AST helpers."""

import ast

import pytest

from pyxplod.ast_utils import (
    analyze_name_usage,
    bound_names,
    create_import_statement,
    deepen_relative_imports,
    extract_imports,
    filter_imports_for_names,
    find_definitions,
    is_future_import,
)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("a = b = 1", {"a", "b"}),
        ("a, (b, *c) = x", {"a", "b", "c"}),
        ("a += 1", {"a"}),
        ("del a", {"a"}),
        ("a: int = 1", {"a"}),
        ("a.b = a[0] = 1", set()),
        ("import os.path, sys as system", {"os", "system"}),
        ("from x import y as z, w", {"z", "w"}),
        ("def f(a):\n    b = 1", {"f"}),
        ("async def f(): pass", {"f"}),
        ("class C:\n    b = 1", {"C"}),
        ("for a in x:\n    b = a", {"a", "b"}),
        ("with x as a: pass", {"a"}),
        ("try:\n    import a\nexcept E as b:\n    c = 1\nexcept F:\n    pass", {"a", "b", "c"}),
        ("a = [b for b in x]", {"a"}),
        ("a = [b := c for c in x]", {"a", "b"}),
        ("a = lambda b: (c := b)", {"a"}),
        ("match x:\n    case [a, *b]: pass\n    case {'k': 1, **c}: pass", {"a", "b", "c"}),
        ("match x:\n    case [*_]: pass\n    case {'k': 1}: pass\n    case _: pass", set()),
    ],
)
def test_bound_names_when_statement_binds_then_reports_module_names(code: str, expected: set[str]) -> None:
    """Only names that reach the module scope count."""
    assert bound_names(ast.parse(code).body[0]) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("@deco.rator(arg)\ndef f(x=default): return os.path.join(x)", {"deco", "arg", "default", "os", "x"}),
        ("def f(a: 'Path | None') -> 'list[Thing]': ...", {"Path", "Thing", "list"}),
        ("async def f() -> 'Result': ...", {"Result"}),
        ("class C:\n    a: 'Path'", {"a", "Path"}),
        ("def f(a: Literal['not code!']): ...", {"Literal"}),
        ("def f():\n    return 'Path'", set()),
    ],
)
def test_analyze_name_usage_when_names_used_then_reports_them(code: str, expected: set[str]) -> None:
    """Decorators, defaults and quoted annotations count; ordinary strings do not."""
    assert analyze_name_usage(ast.parse(code).body[0]) == expected


def test_filter_imports_when_some_unused_then_drops_only_those() -> None:
    """Aliases are filtered one by one, and star imports always stay."""
    tree = ast.parse("import os.path, sys\nimport re\nfrom .a import b as c, d\nfrom e import *\nfrom g import h")
    kept = filter_imports_for_names(extract_imports(tree), {"os", "c"})
    assert [ast.unparse(node) for node in kept] == ["import os.path", "from .a import b as c", "from e import *"]


def test_find_definitions_when_async_function_then_included() -> None:
    """Async functions are definitions too; nested ones are not."""
    tree = ast.parse("async def f():\n    def inner(): ...\nif x:\n    def g(): ...")
    assert [node.name for node in find_definitions(tree)] == ["f"]


def test_create_import_statement_when_unparsed_then_is_relative() -> None:
    """The generated code is a relative import."""
    assert ast.unparse(create_import_statement("mod", "a", "b")) == "from .mod import a, b"


def test_deepen_relative_imports_when_nested_then_all_changed() -> None:
    """Imports inside functions move with the module as well."""
    tree = ast.parse("import os\nfrom . import a\ndef f():\n    from ..b import c\n")
    assert deepen_relative_imports(tree)
    assert ast.unparse(tree) == "import os\nfrom .. import a\n\ndef f():\n    from ...b import c"
    assert not deepen_relative_imports(ast.parse("import os\nfrom os import path"))


def test_is_future_import_when_other_import_then_false() -> None:
    """Only `__future__` imports qualify."""
    results = [is_future_import(node) for node in ast.parse("from __future__ import annotations\nimport os").body]
    assert results == [True, False]
