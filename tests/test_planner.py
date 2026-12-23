# this_file: tests/test_planner.py
"""Tests for the decision what may move and what must stay."""

import ast

import pytest

from pyxplod.planner import plan_module


def plan(code: str) -> tuple[list[str], list[str]]:
    """Return the names of extracted definitions and of shared variables."""
    result = plan_module(ast.parse(code))
    return [node.name for node in result.definitions], sorted(result.shared_names)


@pytest.mark.parametrize(
    ("code", "extracted", "shared"),
    [
        # Movable
        ("def f(): return 1", ["f"], []),
        ("def f(): return f()", ["f"], []),
        ("def g(): return f()\ndef f(): return 1", ["g", "f"], []),
        ("X = 1\ndef f(): return X", ["f"], ["X"]),
        ("X: int = 1\ndef f(): return X", ["f"], ["X"]),
        ("X = Y = []\ndef f(): return X", ["f"], ["X", "Y"]),
        ("X = 1\nY = [X]\ndef f(): return Y", ["f"], ["X", "Y"]),
        ("UNUSED = 1\ndef f(): return 1", ["f"], []),
        ("import os, os.path\ndef f(): return os.path.sep", ["f"], []),
        ("import logging\nlog = logging.getLogger(__name__)\ndef f(): log.info('')", ["f"], ["log"]),
        ("X = 1\nprint(X)\nY = -2 * 3\ndef f(): return Y", ["f"], ["Y"]),
        ("X = 1\n'docs'\npass\nY = int('2')\ndef f(): return X + Y", ["f"], ["X", "Y"]),
        ("print()\nX = int('2')\ndef f(): return X", ["f"], ["X"]),
        # A needed name is rebound, conditional, or not a plain variable
        ("X = 1\nX = 2\ndef f(): return X", [], []),
        ("X = 1\ndef f(): return X\nX += 1", [], []),
        ("X = 1\ndef f(): return X\ndef g():\n    global X\n    X = 2", [], []),
        ("try:\n    import a\nexcept ImportError:\n    a = None\ndef f(): return a", [], []),
        ("A, B = 1, 2\ndef f(): return A", [], []),
        ("X = [(Y := 1)]\ndef f(): return X", [], []),
        ("X: int\ndef f(): return X", [], []),
        ("def f(): return 1\ndef f(): return 2", [], []),
        ("def g(): return 1\nX = g()\ndef f(): return X", ["g"], []),
        ("X = globals()\ndef f(): return X", [], []),
        # Depends on the module itself
        ("def f(): return __name__", [], []),
        ("def f(): return globals()", [], []),
        ("def __getattr__(name): return name", [], []),
        # Circular, and depending on something circular
        ("def f(): return g()\ndef g(): return f()\ndef h(): return f()\ndef i(): return 1", ["i"], []),
        # Would run earlier than before
        ("X = 1\nprint(X)\nY = int('2')\ndef f(): return Y", [], []),
        ("def f(): return C\nprint()\nclass C(B): pass", ["C"], []),
        ("def f(): return C\nprint()\nclass C: pass", ["f", "C"], []),
        ("def f(): return g()\nprint()\ndef g(a=h()): pass", ["g"], []),
        ("def f(): return g()\nprint()\ndef g(*, a, b=h()): pass", ["g"], []),
        ("def f(): return g()\nprint()\ndef g(*, a): pass", ["f", "g"], []),
        ("def f(): return a\nimport a\ndef g(): return 1", ["g"], []),
        ("X = 1\nprint(X)\nimport a\ndef f(): return a", [], []),
    ],
)
def test_plan_module_when_analyzed_then_moves_only_what_is_safe(
    code: str, extracted: list[str], shared: list[str]
) -> None:
    """Each case names what moves; everything else stays in the module."""
    assert plan(code) == (extracted, shared)
