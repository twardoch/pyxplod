# ruff: noqa: E501  # Whole programs on one line are easier to scan here.
# this_file: tests/test_regressions.py
"""Small programs that an explosion once broke. Each runs before and after."""

from pathlib import Path

import pytest

from pyxplod.cli import main
from tests.test_behaviour import METHODS, run

REGISTRY = "R = []\ndef register(f):\n    R.append(f.__name__)\n    return f\n"

# name -> (files, arguments for Python)
PROGRAMS: dict[str, tuple[dict[str, str], list[str]]] = {
    "top_level_module": (
        {"shop.py": "import json\nRATE = 2\ndef twice(x):\n    return json.dumps(x * RATE)\n"},
        ["-c", "from shop import twice; print(twice(2))"],
    ),
    "top_level_script": (
        {
            "tool.py": "import sys\nX = 1\ndef run():\n    print(X, sys.argv[1:])\nif __name__ == '__main__':\n    run()\n"
        },
        ["tool.py", "a"],
    ),
    "module_with_main_guard": (
        {"pkg/__init__.py": "", "pkg/mod.py": "def run():\n    print('ran')\nif __name__ == '__main__':\n    run()\n"},
        ["-m", "pkg.mod"],
    ),
    "top_level_logger_name": (
        {"mod.py": "import logging\nlog = logging.getLogger(__name__)\ndef f():\n    return log.name\n"},
        ["-c", "import mod; print(mod.f())"],
    ),
    "value_computed_after_decorators": (
        {"mod.py": f"{REGISTRY}@register\ndef a(): ...\nNAMES = sorted(R)\ndef show():\n    return NAMES\n"},
        ["-c", "import mod; print(mod.show())"],
    ),
    "value_computed_after_unused_one": (
        {
            "mod.py": "data = {'name': 1, 'x': 2}\nNAME = data.pop('name')\nREST = list(data)\ndef f():\n    return REST\n"
        },
        ["-c", "import mod; print(mod.f(), mod.NAME)"],
    ),
    "import_between_variables": (
        {
            "seq.py": "X = 1\nimport other\nY = print('computed')\ndef get():\n    return X, Y\n",
            "other.py": "print('other')\n",
        },
        ["-c", "import seq; print(seq.get())"],
    ),
    "class_named_like_a_builtin": (
        {"mod.py": "class List: pass\nX = list('ab')\nprint(X)\n"},
        ["-c", "import mod"],
    ),
    "value_that_detects_a_script": (
        {"app.py": "DEBUG = __name__ == '__main__'\ndef run():\n    print(DEBUG)\nrun()\n"},
        ["-m", "app"],
    ),
    "module_annotations": (
        {"rec.py": "RATE: int = 2\ndef price():\n    return RATE\n"},
        ["-c", "import rec, typing; print(typing.get_type_hints(rec), rec.price())"],
    ),
    "import_after_computed_value": (
        {
            "a.py": "import os\nX = os.environ.setdefault('K', 'v')\nimport b\ndef f():\n    return X, b.K\n",
            "b.py": "import os\nK = os.environ.get('K')\n",
        },
        ["-c", "import a; print(a.f())"],
    ),
    "registration_order": (
        {"mod.py": f"{REGISTRY}@register\ndef first():\n    return second()\n@register\ndef second():\n    return R\n"},
        ["-c", "import mod; print(mod.first())"],
    ),
    "indirect_dependency_on_later_class": (
        {
            "mod.py": "R = {}\ndef g():\n    return h()\nR['a'] = 1\nclass A:\n    t = dict(R)\ndef h():\n    return A.t\n",
        },
        ["-c", "import mod; print(mod.g())"],
    ),
    "conditional_star_import": (
        {
            "p/__init__.py": "",
            "p/slow.py": "def enc(x):\n    return -x\n",
            "p/mod.py": "try:\n    from .fast import *\nexcept ImportError:\n    from .slow import *\ndef f():\n    return enc(1)\n",
        },
        ["-c", "from p import mod; print(mod.f())"],
    ),
    "late_star_import_in_a_cycle": (
        {
            "p/__init__.py": "",
            "p/a.py": "def base():\n    return 1\nfrom .b import *\ndef f():\n    return top()\n",
            "p/b.py": "from .a import base\ndef top():\n    return base() + 1\n",
        },
        ["-c", "from p import a; print(a.f())"],
    ),
    "early_star_imports": (
        {"mod.py": "from os.path import *\nfrom math import *\ndef f():\n    return basename('a/b'), sqrt(4)\n"},
        ["-c", "import mod; print(mod.f())"],
    ),
    "package_attribute": (
        {
            "p/__init__.py": "",
            "p/mod.py": "import importlib\ndef f():\n    return 1\nother = importlib.import_module('.x', __package__)\n",
            "p/x.py": "V = 3\n",
        },
        ["-c", "from p import mod; print(mod.other.V)"],
    ),
    "resources_by_module_name": (
        {
            "p/__init__.py": "",
            "p/mod.py": "import pkgutil\ndef f():\n    return 1\nTEXT = pkgutil.get_data(__name__, 'x.py')\n",
            "p/x.py": "V = 3\n",
        },
        ["-c", "from p import mod; print(mod.TEXT)"],
    ),
    "generated_name_bound_in_package": (
        {
            "p/__init__.py": "def run_server():\n    from .run import server\n    return server()\n",
            "p/run.py": "def server():\n    return 'up'\n",
        },
        ["-c", "import p; print(p.run_server(), p.run_server())"],
    ),
}


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("name", PROGRAMS)
def test_program_when_exploded_then_output_is_unchanged(tmp_path: Path, name: str, method: str) -> None:
    """The original defines the expected output."""
    files, arguments = PROGRAMS[name]
    for path, code in files.items():
        (tmp_path / "in" / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "in" / path).write_text(code)
    main(str(tmp_path / "in"), str(tmp_path / "out"), method)
    assert run(tmp_path / "out", *arguments) == run(tmp_path / "in", *arguments)
