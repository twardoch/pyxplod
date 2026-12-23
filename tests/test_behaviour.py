# this_file: tests/test_behaviour.py
"""The test that matters: exploded code must behave like the original.

Each project runs in a subprocess before and after the explosion.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import pyxplod
from pyxplod.cli import main

METHODS = ["files", "dirs"]

# A package that uses most features that can go wrong when code moves.
SHOP = {
    "shop/__init__.py": '''"""The shop."""
from .models import Item, total
from .service import Service

def describe() -> str:
    return f"{Item('a', 1)} {total([])}"
''',
    "shop/models.py": '''"""Models."""
from __future__ import annotations

import os.path
from dataclasses import dataclass
from functools import singledispatch

RATE: float = 1.5
_registry: list[str] = []
sep = os.path.sep

def register(cls: type) -> type:
    _registry.append(cls.__name__)
    return cls

@register
@dataclass
class Item:
    name: str
    price: float

    def taxed(self) -> float:
        return self.price * RATE

@register
class Special(Item):
    def taxed(self) -> float:
        return super().taxed() + len(sep)

def total(items: list[Item]) -> float:
    return sum(item.taxed() for item in items)

@singledispatch
def show(value: object) -> str:
    return "object"

@show.register
def _(value: int) -> str:
    return "int"

assert _registry == ["Item", "Special"]
''',
    "shop/service.py": '''import logging
import typing
from . import models
from .models import Item as Thing

try:
    import tomllib_missing as toml
except ImportError:
    toml = None

logger = logging.getLogger(__name__)
console = {"lines": 0}
_calls = 0

class Console:
    """Its file must not hide the variable `console`."""

    def write(self) -> int:
        console["lines"] += 1
        return console["lines"]

class Class:
    pass

def count() -> int:
    global _calls
    _calls += 1
    return _calls

def is_even(n: int) -> bool:
    return n == 0 or is_odd(n - 1)

def is_odd(n: int) -> bool:
    return n != 0 and is_even(n - 1)

def has_toml() -> bool:
    return toml is not None

async def fetch() -> str:
    from .models import total
    return f"{total([Thing('x', 2)])}"

class Service:
    item: "Thing"

    def names(self) -> list[str]:
        return [logger.name, __class__.__name__, *models._registry]

console["lines"] += 10
SERVICE = Service()
''',
    "shop/__main__.py": """import asyncio
import typing
import shop
from shop import models, service

def run() -> None:
    print(shop.__doc__, shop.describe(), models.__doc__)
    print(models.total([models.Item("a", 2), models.Special("b", 4)]))
    print(models.show(1), models.show("x"), models.RATE, models._registry)
    print(service.Console().write(), service.Console().write(), service.console)
    print(service.count(), service.count(), service._calls)
    print(service.is_even(4), service.has_toml(), service.Class.__name__)
    print(asyncio.run(service.fetch()), service.SERVICE.names())
    print(typing.get_type_hints(service.Service)["item"].__name__)

if __name__ == "__main__":
    run()
""",
}


def run(directory: Path, *arguments: str) -> str:
    """Run Python in a directory and return its output."""
    command = [sys.executable, "-B", *arguments]
    result = subprocess.run(command, cwd=directory, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("method", METHODS)
def test_package_when_exploded_then_output_is_unchanged(tmp_path: Path, method: str) -> None:
    """Shared state, inheritance, decorators, recursion and more survive."""
    source, target = tmp_path / "in", tmp_path / "out"
    for path, code in SHOP.items():
        (source / path).parent.mkdir(parents=True, exist_ok=True)
        (source / path).write_text(code)
    main(str(source), str(target), method)
    assert run(target, "-m", "shop") == run(source, "-m", "shop")

    prefix = "service/" if method == "dirs" else "service_"
    extracted = {path.relative_to(target / "shop").as_posix() for path in target.rglob("*.py")}
    assert {f"{prefix}service.py", f"{prefix}fetch.py", f"{prefix}common.py"} <= extracted
    assert not {f"{prefix}count.py", f"{prefix}is_even.py", f"{prefix}has_toml.py"} & extracted


@pytest.mark.parametrize("method", METHODS)
def test_pyxplod_when_it_explodes_itself_then_still_works(tmp_path: Path, method: str) -> None:
    """The exploded pyxplod produces the same files as the original."""
    package = Path(pyxplod.__file__).parent
    source, exploded = tmp_path / "in", tmp_path / "exploded"
    shutil.copytree(package, source / "pyxplod", ignore=shutil.ignore_patterns("__pycache__"))
    main(str(source), str(exploded), method)
    assert len(list(exploded.rglob("*.py"))) > 3 * len(list(source.rglob("*.py")))

    results = []
    for directory in (source, exploded):
        target = tmp_path / f"by_{directory.name}"
        run(directory, "-m", "pyxplod", str(source), str(target), "--method", method)
        results.append({path.relative_to(target): path.read_bytes() for path in target.rglob("*.py")})
    assert results[0] == results[1]
    assert results[0]
