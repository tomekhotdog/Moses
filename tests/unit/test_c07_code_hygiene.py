"""C07 code hygiene: docstrings, resource safety, import effects, dead imports, footguns."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c07_code_hygiene import CodeHygiene, RuleConfig
from moses.models import Codebase, SourceFile


def _cb(text: str) -> Codebase:
    return Codebase(root=Path("."), files=[SourceFile(path=Path("m.py"), relpath="m.py", text=text)])


MISSING_DOC = "def api(x):\n    return x\n"
HAS_DOC = '"""Module doc."""\ndef api(x):\n    """Doc."""\n    return x\n'
UNSAFE_OPEN = "def r(p):\n    f = open(p)\n    return f.read()\n"
SAFE_OPEN = "def r(p):\n    with open(p) as f:\n        return f.read()\n"
IMPORT_EFFECT = "import os\nprint('loading')\nX = 1\n"
UNUSED_IMPORT = "import os\nimport sys\nprint(sys.argv)\n"
DANGEROUS = "def f(x, acc=[]):\n    eval(x)\n    return acc\n"
FUTURE_IMPORT = '"""Doc."""\nfrom __future__ import annotations\nX = 1\n'
DATACLASS_NO_DOC = (
    '"""Doc."""\nfrom dataclasses import dataclass\n\n@dataclass\nclass Point:\n    x: int\n'
)
PLAIN_CLASS_NO_DOC = '"""Doc."""\nclass Widget:\n    def go(self):\n        return 1\n'


def test_missing_docstring_flagged():
    r = CodeHygiene().evaluate(_cb(MISSING_DOC), RuleConfig())
    missing = [v for v in r.violations if v["reason"] == "missing_docstring"]
    assert len(missing) == 1
    assert missing[0]["function"] == "api"

    r_ok = CodeHygiene().evaluate(_cb(HAS_DOC), RuleConfig())
    assert all(v["reason"] != "missing_docstring" for v in r_ok.violations)


def test_open_outside_with_flagged():
    r = CodeHygiene().evaluate(_cb(UNSAFE_OPEN), RuleConfig())
    assert any(v["reason"] == "resource_unsafe" for v in r.violations)

    r_ok = CodeHygiene().evaluate(_cb(SAFE_OPEN), RuleConfig())
    assert all(v["reason"] != "resource_unsafe" for v in r_ok.violations)


def test_import_side_effect_flagged():
    r = CodeHygiene().evaluate(_cb(IMPORT_EFFECT), RuleConfig())
    effects = [v for v in r.violations if v["reason"] == "import_side_effect"]
    assert len(effects) == 1
    assert effects[0]["line"] == 2  # the print, not the X = 1 assignment


def test_unused_import_flagged():
    r = CodeHygiene().evaluate(_cb(UNUSED_IMPORT), RuleConfig())
    unused = [v for v in r.violations if v["reason"] == "unused_import"]
    assert len(unused) == 1
    assert unused[0]["function"] == "os"
    assert all("sys" != v["function"] for v in unused)


def test_future_import_not_flagged_as_unused():
    # __future__ imports are compiler directives, never referenced by name.
    r = CodeHygiene().evaluate(_cb(FUTURE_IMPORT), RuleConfig())
    assert all(v["reason"] != "unused_import" for v in r.violations)


def test_private_module_docstrings_exempt():
    cb = Codebase(
        root=Path("."),
        files=[SourceFile(path=Path("_helpers.py"), relpath="_helpers.py", text=MISSING_DOC)],
    )
    r = CodeHygiene().evaluate(cb, RuleConfig())
    assert all(v["reason"] != "missing_docstring" for v in r.violations)


def test_dataclass_without_docstring_exempt():
    # TinyType-family classes (dataclass/Enum/NamedTuple/...) are data, not API surface.
    r = CodeHygiene().evaluate(_cb(DATACLASS_NO_DOC), RuleConfig())
    assert all(v["reason"] != "missing_docstring" for v in r.violations)


def test_plain_class_without_docstring_flagged():
    r = CodeHygiene().evaluate(_cb(PLAIN_CLASS_NO_DOC), RuleConfig())
    missing = [v for v in r.violations if v["reason"] == "missing_docstring"]
    assert [v["function"] for v in missing] == ["Widget"]


def test_dangerous_constructs_flagged():
    r = CodeHygiene().evaluate(_cb(DANGEROUS), RuleConfig())
    dangerous = [v for v in r.violations if v["reason"] == "dangerous_construct"]
    assert len(dangerous) == 2  # eval call + mutable default argument


def test_clean_module_no_violations():
    r = CodeHygiene().evaluate(_cb(HAS_DOC), RuleConfig())
    assert r.status == "measured"
    assert r.violations == []
    assert r.score_contribution == 100.0


def test_test_files_ignored():
    cb = Codebase(
        root=Path("."),
        files=[
            SourceFile(
                path=Path("tests/test_x.py"),
                relpath="tests/test_x.py",
                text=UNSAFE_OPEN + IMPORT_EFFECT + DANGEROUS,
            )
        ],
    )
    r = CodeHygiene().evaluate(cb, RuleConfig())
    assert r.status == "not_measured"


UNSAFE_ACQUIRE = "def f(lock):\n    lock.acquire()\n    return 1\n"
WITH_LOCK = "def f(lock):\n    with lock:\n        return 1\n"
BUILTINS_EVAL = "import builtins\n\ndef f(x):\n    return builtins.eval(x)\n"
TORCH_LIKE_EVAL = "def f(model):\n    model.eval()\n    return model\n"


def test_bare_acquire_flagged_with_lock_clean():
    r = CodeHygiene().evaluate(_cb(UNSAFE_ACQUIRE), RuleConfig())
    assert any(v["reason"] == "resource_unsafe" for v in r.violations)
    clean = CodeHygiene().evaluate(_cb(WITH_LOCK), RuleConfig())
    assert not any(v["reason"] == "resource_unsafe" for v in clean.violations)


def test_builtins_eval_flagged_but_method_eval_clean():
    # builtins.eval is the no-import disguise; model.eval() is everyday torch.
    r = CodeHygiene().evaluate(_cb(BUILTINS_EVAL), RuleConfig())
    assert any(v["reason"] == "dangerous_construct" for v in r.violations)
    clean = CodeHygiene().evaluate(_cb(TORCH_LIKE_EVAL), RuleConfig())
    assert not any(v["reason"] == "dangerous_construct" for v in clean.violations)
