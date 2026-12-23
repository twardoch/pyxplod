# ruff: noqa: E501  # Whole programs on one line are easier to scan here.
# this_file: tests/test_effects.py
"""Tests for telling passive statements from those that run code."""

import ast

import pytest

from pyxplod.effects import runs_code


@pytest.mark.parametrize(
    "code",
    [
        "pass",
        "'docstring'",
        "import a",
        "from a import b",
        "X = -1",
        "X = Y = ['a', {'b': (1, 2)}]",
        "X: int",
        "X: int = 1",
        "def f(a, b=1, *, c, d=X): g()",
        "async def f(): g()",
        "class C: pass",
        "class C(ValueError):\n    'doc'\n    a: int = 1\n    def f(self): g()",
        "@dataclass(frozen=True)\nclass C:\n    a: int",
        "@dataclasses.dataclass\nclass C:\n    @abc.abstractmethod\n    def f(self): ...\n    @f.setter\n    def f(self, x): ...",
    ],
)
def test_runs_code_when_statement_is_passive_then_false(code: str) -> None:
    """These can run at any time."""
    assert not runs_code(ast.parse(code).body[0])


@pytest.mark.parametrize(
    "code",
    [
        "f()",
        "X = f()",
        "X = Y",
        "X.a = 1",
        "X.a: int = 1",
        "X: int = f()",
        "if X: pass",
        "@register\ndef f(): ...",
        "@dataclass(eq=f())\nclass C: ...",
        "def f(a=g()): ...",
        "def f(*, a=g()): ...",
        "class C(Base): ...",
        "class C(a.Base): ...",
        "class C(metaclass=M): ...",
        "class C:\n    a = f()",
        "class C:\n    @register\n    def f(self): ...",
    ],
)
def test_runs_code_when_statement_may_have_effects_then_true(code: str) -> None:
    """These must keep their order."""
    assert runs_code(ast.parse(code).body[0])
