"""C07 code hygiene: resource safety, import effects, dead imports, footguns."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c07_code_hygiene import CodeHygiene, RuleConfig
from moses.models import Codebase, SourceFile


def _cb(text: str, relpath: str = "m.py") -> Codebase:
    return Codebase(root=Path("."), files=[SourceFile(path=Path(relpath), relpath=relpath, text=text)])


def _reasons(text: str) -> list[tuple[str, str, int]]:
    return [(v.reason, v.symbol, v.line) for v in CodeHygiene().detect(_cb(text), RuleConfig())]


HAS_DOC = '"""Module doc."""\ndef api(x):\n    """Doc."""\n    return x\n'
UNSAFE_OPEN = "def r(p):\n    f = open(p)\n    return f.read()\n"
SAFE_OPEN = "def r(p):\n    with open(p) as f:\n        return f.read()\n"
IMPORT_EFFECT = "import os\nprint('loading')\nX = os.sep\n"
UNUSED_IMPORT = "import os\nimport sys\nprint(sys.argv)\n"
DANGEROUS = "def f(x, acc=[]):\n    eval(x)\n    return acc\n"
FUTURE_IMPORT = '"""Doc."""\nfrom __future__ import annotations\nX = 1\n'


def test_open_outside_with_flagged():
    assert ("resource_unsafe", "r", 2) in _reasons(UNSAFE_OPEN)
    assert _reasons(SAFE_OPEN) == []


def test_import_side_effect_flagged():
    effects = [found for found in _reasons(IMPORT_EFFECT) if found[0] == "import_side_effect"]
    assert [line for _reason, _symbol, line in effects] == [2]  # the print, not the X = assignment


def test_unused_import_flagged():
    unused = [symbol for reason, symbol, _line in _reasons(UNUSED_IMPORT) if reason == "unused_import"]
    assert unused == ["os"]


def test_future_import_not_flagged_as_unused():
    # __future__ imports are compiler directives, never referenced by name.
    assert _reasons(FUTURE_IMPORT) == []


def test_dangerous_constructs_flagged():
    dangerous = [found for found in _reasons(DANGEROUS) if found[0] == "dangerous_construct"]
    assert len(dangerous) == 2  # eval call + mutable default argument


def test_clean_module_no_violations():
    assert _reasons(HAS_DOC) == []


def test_test_files_ignored():
    codebase = _cb(UNSAFE_OPEN + IMPORT_EFFECT + DANGEROUS, relpath="tests/test_x.py")
    assert CodeHygiene().detect(codebase, RuleConfig()) is None


UNSAFE_ACQUIRE = "def f(lock):\n    lock.acquire()\n    return 1\n"
WITH_LOCK = "def f(lock):\n    with lock:\n        return 1\n"
BUILTINS_EVAL = "import builtins\n\ndef f(x):\n    return builtins.eval(x)\n"
TORCH_LIKE_EVAL = "def f(model):\n    model.eval()\n    return model\n"


def test_bare_acquire_flagged_with_lock_clean():
    assert any(reason == "resource_unsafe" for reason, _symbol, _line in _reasons(UNSAFE_ACQUIRE))
    assert _reasons(WITH_LOCK) == []


def test_builtins_eval_flagged_but_method_eval_clean():
    # builtins.eval is the no-import disguise; model.eval() is everyday torch.
    assert any(reason == "dangerous_construct" for reason, _symbol, _line in _reasons(BUILTINS_EVAL))
    assert _reasons(TORCH_LIKE_EVAL) == []
