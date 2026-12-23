# pyxplod

`pyxplod` splits Python modules: it moves each top-level class and function into a file of its own, and leaves imports in their place. The exploded project keeps its public API, so `from mod import MyClass` still works.

Use it to break up a module that has grown too large, or to feed a code base to tools that prefer small files. The input is never modified.

## Install

```bash
uv tool install pyxplod   # or: uvx pyxplod, pip install pyxplod
```

Python 3.10 or newer is required.

## Use

```bash
pyxplod INPUT_DIR OUTPUT_DIR [--method files|dirs] [--verbose]
```

`OUTPUT_DIR` must be new or empty, and neither directory may contain the other. The exit code is not 0 if the arguments are invalid or any file could not be processed. A file with a syntax error is skipped and is missing from the output.

Take this `shop.py`:

```python
import json

RATE = 1.2


def taxed(price):
    return price * RATE


class Item:
    def __init__(self, price):
        self.price = taxed(price)

    def dump(self):
        return json.dumps(self.price)
```

| `--method files` (default) | `--method dirs`    | Contents                               |
| -------------------------- | ------------------ | -------------------------------------- |
| `shop.py`                  | `shop/__init__.py` | imports, and all code that did not move |
| `shop_taxed.py`            | `shop/taxed.py`    | `taxed`                                |
| `shop_item.py`             | `shop/item.py`     | `Item`                                 |
| `shop_common.py`           | `shop/common.py`   | `RATE`, because `taxed` uses it        |

Each new file imports only what it needs. This is `shop/item.py`:

```python
import json
from .taxed import taxed


class Item:
    def __init__(self, price):
        self.price = taxed(price)

    def dump(self):
        return json.dumps(self.price)
```

From Python, call `pyxplod.main("src", "out", method="dirs")`. It raises `SystemExit` where the command would fail.

## What stays in the original module

`pyxplod` moves code only when that is safe. A class or function stays where it is if it

- uses `global`, `globals()`, `eval`, `exec`, `__name__` or `__file__`;
- is part of a circular dependency, such as two functions that call each other;
- needs a name that cannot move: one that is assigned more than once, or is set inside `if`, `try`, `for` or `with`. That includes imports under `if TYPE_CHECKING:`;
- needs an import that comes after the first class, function or variable;
- needs a class or decorated function further down, and importing that early would change the order in which code runs;
- depends on something else that stays.

`setup.py`, `conftest.py`, `test_*.py` and `*_test.py` are always copied whole, because other tools expect their content in that file.

With `--method dirs`, some modules are still handled by the `files` method, because a package would break them: `__init__.py`, `__main__.py` and similar, `mod.py` next to a directory `mod/`, and modules that use `__file__`, `__package__` or `__name__` (other than to name a logger). The last group includes scripts with `if __name__ == "__main__":`.

## Limitations

- **Comments and formatting are lost** in every module that is split, because the code is regenerated from its syntax tree. Run a formatter afterwards. Modules with nothing to extract are copied unchanged.
- **Scripts in subdirectories need `python -m`.** Imports between generated files are relative there, so run `python -m package.module` instead of `python package/module.py`. Modules at the top of `INPUT_DIR` use absolute imports, unless they belong to a package.
- **Replacing a module's attributes from outside has less effect.** After `mock.patch("shop.taxed")`, `Item` still calls the original, which it imports from its own file.
- **Loggers of scripts change their name.** `logging.getLogger(__name__)` gives `tool` instead of `__main__` when you run `tool.py` directly.
- **`__module__` changes**, for example to `shop.item`. This affects pickles, `repr` and tracebacks.
- Only `.py` files are written. Copy data files yourself.

As a check, the test suites of three projects were run on exploded copies, with the same result for both methods: click passed 99.3% of 2681 tests, Jinja 99% of 911, and packaging 99.9% of 64243. The failures inspected came from the limitations on attributes and `__module__`.

## Develop

```bash
uv sync
uv run pytest --cov
uv run mypy
uv run ruff check . && uv run ruff format .
```

| Module          | Role                                                             |
| --------------- | ---------------------------------------------------------------- |
| `cli.py`        | command line, logging and progress                               |
| `planner.py`    | decides what can move                                            |
| `effects.py`    | tells passive statements from those that run code                |
| `processors.py` | writes the files for both methods                                |
| `ast_utils.py`  | finds bound and used names, builds imports                       |
| `file_utils.py` | finds files, checks paths, picks file names                      |

The version comes from git tags through `hatch-vcs`; the build writes the ignored file `src/pyxplod/__version__.py`. Pushing a tag such as `v1.2.3` builds the package, creates the GitHub release and publishes to PyPI. `./publish.sh` does the same from the command line.

## License

MIT
