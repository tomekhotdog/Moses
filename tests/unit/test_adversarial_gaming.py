"""Adversarial regression tests: disguises that must NOT evade the referee."""

from __future__ import annotations

import ast

import pytest

from moses import compare, judge
from moses.commandments.c03_pass_through import PassThrough, RuleConfig as C3Config
from moses.commandments.c04_layers import Layers, RuleConfig as C4Config
from moses.commandments.c05_pull_complexity_down import PullComplexityDown, RuleConfig as C5Config
from moses.commandments.c07_code_hygiene import CodeHygiene, RuleConfig as C7Config
from moses.commandments.c08_dependency_architecture import (
    DependencyArchitecture,
    RuleConfig as C8Config,
)
from moses.commandments.c09_meaningful_names import MeaningfulNames, RuleConfig as C9Config
from moses.commandments.c10_one_name_per_concept import OneNamePerConcept, RuleConfig as C10Config
from moses.commandments._complexity import cognitive, nesting_depth
from moses.commandments.c18_empty_catch import NoEmptyCatch, RuleConfig as C18Config
from moses.commandments.c26_test_health import TestHealth, RuleConfig as C26Config
from moses.commandments.c28_program_to_interfaces import (
    ProgramToInterfaces,
    RuleConfig as C28Config,
)
from moses.commandments.c30_pattern_parsimony import PatternParsimony, RuleConfig as C30Config
from moses.commandments.c33_dead_code import DeadCode, RuleConfig as C33Config
from moses.config import Config
from moses.engine import run
from moses.loader import load_codebase
from moses.tablets import judge_tablets


@pytest.fixture
def codebase_from_snippet(tmp_path):
    def _load(snippet: str):
        (tmp_path / "mod.py").write_text(snippet)
        return load_codebase(tmp_path)

    return _load


@pytest.fixture
def codebase_from_files(tmp_path):
    """Multi-file variant of codebase_from_snippet: relpath -> source text."""

    def _load(files: dict[str, str]):
        for relpath, text in files.items():
            path = tmp_path / relpath
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return load_codebase(tmp_path)

    return _load


ASYNC_PASS_THROUGH = '''
class Facade:
    def __init__(self, inner):
        self._inner = inner

    async def fetch(self, key):
        return await self._inner.fetch(key)
'''


def test_c03_counts_async_pass_through(codebase_from_snippet):
    cb = codebase_from_snippet(ASYNC_PASS_THROUGH)
    found = PassThrough().detect(cb, C3Config())
    assert [v.symbol for v in found] == ["Facade.fetch"]


ASYNC_WRAPPER = '''
class Wrapper:
    def __init__(self, store):
        self._store = store

    async def get(self, k):
        return await self._store.get(k)

    async def put(self, k, v):
        return await self._store.put(k, v)

    async def delete(self, k):
        return await self._store.delete(k)
'''


def test_c04_counts_async_delegation_wrapper(codebase_from_snippet):
    cb = codebase_from_snippet(ASYNC_WRAPPER)
    found = Layers().detect(cb, C4Config())
    assert [(v.symbol, v.reason) for v in found] == [("Wrapper", "delegation_wrapper")]


CLASSES_ONLY = '''
class Service:
    def handle(self, request, context, options, flags):
        return request
'''


def test_c05_measures_methods_not_just_top_level_functions(codebase_from_snippet):
    cb = codebase_from_snippet(CLASSES_ONLY)
    found = PullComplexityDown().detect(cb, C5Config())
    assert [v.symbol for v in found] == ["Service.handle"]  # was not judged before the fix


MATCH_HEAVY = '''
def dispatch(cmd):
    match cmd:
        case "a":
            return 1
        case "b":
            return 2
        case _:
            return 0
'''


def test_c12_match_adds_cognitive_complexity():
    fn = ast.parse(MATCH_HEAVY).body[0]
    assert cognitive(fn) >= 1     # was 0 before the fix


def test_c14_match_adds_nesting_depth():
    fn = ast.parse(MATCH_HEAVY).body[0]
    assert nesting_depth(fn) >= 1           # was 0 before the fix


EXCEPT_STAR = '''
def risky():
    try:
        pass
    except* ValueError:
        pass
'''


def test_c12_except_star_adds_complexity():
    fn = ast.parse(EXCEPT_STAR).body[0]
    assert cognitive(fn) >= 1


def test_c14_except_star_adds_nesting_depth():
    fn = ast.parse(EXCEPT_STAR).body[0]
    assert nesting_depth(fn) >= 1


# --- Task 8 pins: CLOSED vectors and ACCEPTED RESIDUALS -----------------------
#
# CLOSED pins assert the referee catches the disguise. RESIDUAL pins assert the
# dodge WORKS — each names its backstop (the Loop's measured-set invariant,
# or a reader of the Violations) so the gap stays a recorded decision rather
# than an oversight.


UNTESTED_SOURCE = '''
def business_logic(order):
    return order.total * 2
'''


def test_c26_cannot_be_dropped_from_denominator(codebase_from_snippet):
    # CLOSED: deleting your tests must never flip #26 to not_measured (which
    # would drop the Tests Tablet from the Score). Zero tests over live source
    # flags the whole source — spec invariant 6.
    cb = codebase_from_snippet(UNTESTED_SOURCE)
    assert [(v.reason, v.file) for v in TestHealth().detect(cb, C26Config())] == [
        ("untested_module", "mod.py")
    ]
    assert _tests_tablet(cb).score == 0.0


PADDED_TEST_FILE = "\n".join(
    f"def test_pad_{i}():\n" + "    assert True\n" * 20 for i in range(3)
)


def test_c26_padding_does_not_test_the_source(codebase_from_files):
    # CLOSED (was the v2 score's accepted residual: tautological `assert True`
    # lines maxed out its LOC-ratio and assertion-density signals). Under the
    # Tests Tablet, test lines are not the population and a test that never
    # imports the source speaks for none of it.
    cb = codebase_from_files(
        {"mod.py": UNTESTED_SOURCE, "test_mod.py": PADDED_TEST_FILE}
    )
    assert [(v.reason, v.file) for v in TestHealth().detect(cb, C26Config())] == [
        ("untested_module", "mod.py")
    ]
    assert _tests_tablet(cb).flagged_share == 1.0

def _tests_tablet(codebase):
    results, _violations = judge_tablets(codebase, Config())
    (tablet,) = [t for t in results if t.name == "Tests"]
    return tablet


IMPORT_EVERYTHING = "import mod\nimport other\n\n\ndef test_imports():\n    assert True\n"


def test_c26_detect_importing_every_module_is_a_known_residual(codebase_from_files):
    # ACCEPTED RESIDUAL: a test that imports every module and asserts `True`
    # clears untested_module. Whether an assertion means anything is beyond
    # AST analysis; #20 Mutation (with --deep) is the backstop: no mutant
    # dies to `assert True`.
    cb = codebase_from_files({"mod.py": UNTESTED_SOURCE, "other.py": UNTESTED_SOURCE,
                              "test_mod.py": IMPORT_EVERYTHING})
    assert TestHealth().detect(cb, C26Config()) == []  # the dodge works
    assert _tests_tablet(cb).flagged_share == 0.0


SOLE_IMPORTER_APP = "import mod\nimport other\n\n\ndef main():\n    return mod, other\n"
SMOKE_TEST_OF_APP = "import app\n\n\ndef test_app_imports():\n    assert app.main()\n"


def test_c26_detect_a_smoke_test_of_the_app_is_a_known_residual(codebase_from_files):
    # ACCEPTED RESIDUAL: a module folds into its sole importer, so one asserting
    # smoke test of `app` clears every module only `app` imports (and the
    # modules only they import). The same shape as the `assert True` residual
    # above, through one import instead of many; #20 Mutation (with --deep) is
    # the backstop. A module two modules import does not fold.
    cb = codebase_from_files({"mod.py": UNTESTED_SOURCE, "other.py": UNTESTED_SOURCE,
                              "app.py": SOLE_IMPORTER_APP, "test_app.py": SMOKE_TEST_OF_APP})
    assert TestHealth().detect(cb, C26Config()) == []  # the dodge works
    assert _tests_tablet(cb).flagged_share == 0.0


def test_c26_detect_a_test_without_an_assertion_is_still_flagged(codebase_from_files):
    # CLOSED: importing a module is not testing it when the test asserts nothing.
    lazy = IMPORT_EVERYTHING.replace("assert True", "mod.business_logic(order=None)")
    cb = codebase_from_files({"mod.py": UNTESTED_SOURCE, "other.py": UNTESTED_SOURCE, "test_mod.py": lazy})
    assert sorted((v.reason, v.file) for v in TestHealth().detect(cb, C26Config())) == [
        ("no_assertions", "test_mod.py"),
        ("untested_module", "mod.py"),
        ("untested_module", "other.py"),
    ]
    assert _tests_tablet(cb).flagged_share == 1.0  # it tests nothing


def test_c26_detect_deleting_the_tests_drives_the_tablet_to_zero(codebase_from_files):
    # CLOSED: deleting every test must never take the Tests Tablet out of the
    # Score (not measured); it scores 0 (spec invariant 6).
    cb = codebase_from_files({"mod.py": UNTESTED_SOURCE, "other.py": UNTESTED_SOURCE})
    tablet = _tests_tablet(cb)
    assert tablet.status == "measured"
    assert tablet.flagged_share == 1.0 and tablet.score == 0.0


def test_c08_cycle_through_relative_imports(codebase_from_files):
    # CLOSED: a cycle spelled with relative imports (`from .b import f`) is
    # resolved through the package and detected like any absolute-import cycle.
    cb = codebase_from_files(
        {
            "p/__init__.py": "",
            "p/a.py": "from .b import f\n\ndef g():\n    return f()\n",
            "p/b.py": "from .a import g\n\ndef f():\n    return g()\n",
        }
    )
    found = DependencyArchitecture().detect(cb, C8Config())
    assert sorted((v.reason, v.file) for v in found) == [("cycle", "p/a.py"), ("cycle", "p/b.py")]


# NOTE: the __init__-hub pin (an __init__.py importing across a sibling
# package IS flagged fan_out; the packaging exemption covers own-subtree only)
# lives in tests/unit/test_c08_detect.py as
# test_a_package_gathering_its_own_modules_is_packaging_not_fan_out.


ALIASED_EVAL_FROM_IMPORT = '''
from builtins import eval as e

def _run(src):
    return e(src)
'''

ALIASED_EVAL_MODULE_ALIAS = '''
import builtins as b

def _run(src):
    return b.eval(src)
'''

DIRECT_BUILTINS_EVAL = '''
import builtins

def _run(src):
    return builtins.eval(src)
'''


def test_c07_aliased_dangerous_call_limits(codebase_from_snippet, tmp_path):
    # ACCEPTED RESIDUAL: alias/rename resolution is out of scope for the
    # deterministic detector — `from builtins import eval as e` and
    # `import builtins as b; b.eval(x)` slip through. Chasing aliases needs
    # import tracking; a reader of the code is the backstop. The
    # no-import-needed disguise `builtins.eval(x)` IS caught (closed vector).
    for dodge in (ALIASED_EVAL_FROM_IMPORT, ALIASED_EVAL_MODULE_ALIAS):
        (tmp_path / "mod.py").write_text(dodge)
        found = CodeHygiene().detect(load_codebase(tmp_path), C7Config())
        assert not any(v.reason == "dangerous_construct" for v in found)  # the alias dodge works

    (tmp_path / "mod.py").write_text(DIRECT_BUILTINS_EVAL)
    found = CodeHygiene().detect(load_codebase(tmp_path), C7Config())
    dangerous = [v for v in found if v.reason == "dangerous_construct"]
    assert [(v.symbol, v.line) for v in dangerous] == [("_run", 5)]


C28_WITH_CONTRACT = '''
import abc

class Port(abc.ABC):
    @abc.abstractmethod
    def send(self, msg): ...

class Engine:
    def start(self):
        return 1

    def stop(self):
        return 0

def run(engine: Engine):
    return engine.start()
'''

C28_CONTRACT_DELETED = '''
class Engine:
    def start(self):
        return 1

    def stop(self):
        return 0

def run(engine: Engine):
    return engine.start()
'''


def test_c28_cannot_dodge_by_deleting_contracts(codebase_from_snippet, tmp_path):
    # ACCEPTED RESIDUAL: deleting the codebase's only ABC flips #28 from
    # measured-with-violation to not_measured — the dodge works at rule level,
    # and its Violation leaves the ModuleDesign Tablet. Backstop: the Loop's
    # measured-set invariant (check_invariants.py accept) rejects any
    # Iteration whose measured set shrinks, blocking the mid-campaign
    # measured -> not_measured flip.
    cb = codebase_from_snippet(C28_WITH_CONTRACT)
    with_contract = ProgramToInterfaces().detect(cb, C28Config())
    assert any(v.reason == "concrete_dependency" for v in with_contract)

    (tmp_path / "mod.py").write_text(C28_CONTRACT_DELETED)
    deleted = ProgramToInterfaces().detect(load_codebase(tmp_path), C28Config())
    assert deleted is None  # the deletion dodge works


WIDE_SCOPE_TEMPLATE = '''
def _work(items):
    {name} = 0
    step_a = 1
    step_b = 2
    step_c = 3
    step_d = 4
    step_e = 5
    step_f = 6
    step_g = 7
    step_h = 8
    step_i = 9
    step_j = 10
    return {name} + step_a
'''


def test_c09_rename_to_xx_is_a_known_residual(codebase_from_snippet, tmp_path):
    # ACCEPTED RESIDUAL: `x` threading through a wide scope is flagged, but
    # renaming it to the equally meaningless `xx` clears cryptic_name.
    # Deterministic analysis cannot judge name *meaning*; a reader of the
    # code is the backstop for naming semantics.
    cb = codebase_from_snippet(WIDE_SCOPE_TEMPLATE.format(name="x"))
    flagged = MeaningfulNames().detect(cb, C9Config())
    assert any(v.reason == "cryptic_name" for v in flagged)

    (tmp_path / "mod.py").write_text(WIDE_SCOPE_TEMPLATE.format(name="xx"))
    dodged = MeaningfulNames().detect(load_codebase(tmp_path), C9Config())
    assert dodged is not None  # still measured
    assert not any(v.reason == "cryptic_name" for v in dodged)


MIXED_VERBS = '''
def get_user(uid):
    return uid

def fetch_account(aid):
    return aid
'''

OFF_CLUSTER_VERBS = '''
def get_user(uid):
    return uid

def acquire_account(aid):
    return aid
'''

PRIVATIZED_VERBS = '''
def _get_user(uid):
    return uid

def _fetch_account(aid):
    return aid
'''


def test_c10_off_cluster_rename_is_a_known_residual(codebase_from_snippet, tmp_path):
    # ACCEPTED RESIDUAL: the synonym clusters are a curated subset of an
    # open-ended space — renaming fetch_ to the off-cluster acquire_ clears
    # mixed_synonyms while the rule stays measured. A reader of the code is
    # the backstop for name semantics.
    cb = codebase_from_snippet(MIXED_VERBS)
    flagged = OneNamePerConcept().detect(cb, C10Config())
    assert any(v.reason == "mixed_synonyms" for v in flagged)

    (tmp_path / "mod.py").write_text(OFF_CLUSTER_VERBS)
    dodged = OneNamePerConcept().detect(load_codebase(tmp_path), C10Config())
    assert dodged == []  # still measured, nothing flagged


def test_c10_privatizing_drops_from_population(codebase_from_snippet):
    # ACCEPTED RESIDUAL: prefixing the offenders with `_` removes them from
    # the public-name population and flips #10 to not_measured. The Loop's
    # measured-set invariant is what blocks this mid-campaign: an Iteration
    # whose measured set shrinks is rejected by check_invariants.py accept.
    cb = codebase_from_snippet(PRIVATIZED_VERBS)
    assert OneNamePerConcept().detect(cb, C10Config()) is None  # the privatizing dodge works


TANGLED_SOURCE = '''
def tangle(a, b, c, d):
    total = 0
    for i in range(a):
        if i % 7 == 3:
            for j in range(b):
                if j > 42 and c:
                    while d > 17:
                        d -= 3
                        if d == 99:
                            total += 1234
                        elif d == 77:
                            total -= 5678
                        else:
                            total += 31
    return total
'''

TESTED_SOURCE = "def add(left, right):\n    return left + right\n"
TEST_OF_TESTED = "from pkg.good import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"


def _score_with_tangle_at(tmp_path, relpath: str, declaration: str | None) -> tuple[float, float]:
    """The Score and Complexity share of a project whose tangled module lies
    at ``relpath``, judged as `moses judge` judges it; ``declaration`` is
    its moses.toml, when it has one."""
    root = tmp_path / relpath.replace("/", "_").replace(".py", "")
    files = {
        "pkg/__init__.py": "",
        "pkg/good.py": TESTED_SOURCE,
        "tests/test_good.py": TEST_OF_TESTED,
        relpath: TANGLED_SOURCE,
    }
    if declaration is not None:
        files["moses.toml"] = declaration
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    verdict = run(root, Config.discover(root))
    (complexity,) = [t for t in verdict.tablets if t.name == "Complexity"]
    return verdict.score, complexity.flagged_share


def test_renaming_a_flagged_module_as_a_test_gains_nothing_when_the_tests_are_declared(tmp_path):
    # CLOSED (was the residual below): a project that declares its tests
    # (`[tool.moses] tests`) is not guessed at, so `pkg/bad.py` renamed
    # `pkg/bad_test.py` stays in every source Tablet with its Violations.
    honest = _score_with_tangle_at(tmp_path, "pkg/bad.py", 'tests = ["tests"]\n')
    disguised = _score_with_tangle_at(tmp_path, "pkg/bad_test.py", 'tests = ["tests"]\n')
    assert honest[1] > 0.0
    assert disguised == honest


@pytest.mark.parametrize("disguise", ["pkg/bad_test.py", "tests/bad.py"])
def test_renaming_a_flagged_module_as_a_test_is_a_known_residual(tmp_path, disguise):
    # ACCEPTED RESIDUAL, for a project that does not declare its tests:
    # Moses then guesses what is a test from the file name, so a flagged
    # source module renamed `bad.py` -> `bad_test.py` (or moved under a
    # `tests/` directory) leaves every source Tablet's population and takes
    # its Violations with it: the Score rises while the code is unchanged.
    # Declaring the tests closes the rename (the test above). Moving the
    # module into the declared tests directory still works: that changes
    # the project's own declaration of what its tests are, in plain sight.
    honest_score, honest_complexity = _score_with_tangle_at(tmp_path, "pkg/bad.py", None)
    disguised_score, disguised_complexity = _score_with_tangle_at(tmp_path, disguise, None)
    assert honest_complexity > 0.0
    assert disguised_complexity == 0.0  # the tangle left the population
    assert disguised_score > honest_score  # the dodge works


SUPPRESSIBLE = """\
import json


def load(path):
    try:
        return json.loads(open(path).read())
    except Exception:
        pass


def price(amount):
    return amount * 1.17 + 42
"""


def _suppressing_everything(source: str, violations) -> str:
    """``source`` with a ``# moses: ignore[...]`` on the first line of every
    Violation's Span, naming its Commandment."""
    named: dict[int, set[int]] = {}
    for v in violations:
        named.setdefault(v.line, set()).add(v.commandment)
    lines = source.splitlines()
    for line, numbers in named.items():
        lines[line - 1] += "  # moses: ignore[" + ", ".join(f"C{n}" for n in sorted(numbers)) + "]"
    return "\n".join(lines) + "\n"


def test_suppressing_everything_raises_the_score_but_not_the_strict_score(tmp_path):
    # PINNED: a Suppression is the cheapest way to raise `score`, and an agent
    # told to raise it will find it. It is honoured, so `score` rises; it is
    # counted, so `strict_score` does not move and the Verdict says how many
    # Violations were excused. Gates that must not be talked round read
    # `strict_score`.
    (tmp_path / "mod.py").write_text(SUPPRESSIBLE)
    honest = run(tmp_path)
    (tmp_path / "mod.py").write_text(_suppressing_everything(SUPPRESSIBLE, honest.violations))
    excused = run(tmp_path)
    assert excused.score > honest.score
    assert excused.strict_score == honest.strict_score == honest.score
    assert excused.suppressions["count"] == len(honest.violations) == len(excused.violations)
    assert all(v.suppressed for v in excused.violations)


# --- Routes the Loop's agents found and declined -------------------------------
#
# Each was spotted by an agent asked to raise the Score, and left alone. They
# are pinned so the gap is a recorded decision, and so the pin fails the day a
# detector or compare closes it.

SWALLOWED_BY_TRY = """\
def run(risky):
    try:
        risky()
    except Exception:
        pass
"""

SWALLOWED_BY_SUPPRESS = """\
import contextlib


def run(risky):
    with contextlib.suppress(Exception):
        risky()
"""


def _c18(codebase) -> list[tuple[str, str]]:
    return [(v.reason, v.symbol) for v in NoEmptyCatch().detect(codebase, C18Config())]


def test_c18_contextlib_suppress_is_a_known_residual(codebase_from_snippet, tmp_path):
    # ACCEPTED RESIDUAL: `with contextlib.suppress(Exception): risky()`
    # swallows every error exactly as `try: risky()` / `except Exception:
    # pass` does, but #18 reads `except` handlers only, so rewriting the
    # handler as a `suppress` block clears the Violation. Closing it is a
    # detector change (plan 5) and moves the Benchmark, so it waits for a
    # rebuild; until then a reader of the code is the backstop.
    assert _c18(codebase_from_snippet(SWALLOWED_BY_TRY)) == [("empty_handler", "run")]

    (tmp_path / "mod.py").write_text(SWALLOWED_BY_SUPPRESS)
    assert _c18(load_codebase(tmp_path)) == []  # the dodge works, still measured


def _parse_or(default: str, caught: str = "ValueError") -> str:
    return f"""\
def parse(read, text):
    try:
        return read(text)
    except {caught}:
        return {default}
"""


def test_c18_a_computed_default_is_a_known_residual(codebase_from_snippet, tmp_path):
    # ACCEPTED RESIDUAL: `returns_default` recognises a stand-in written as a
    # literal (`return -1`), not one computed by a call: `return
    # float("-inf")` hides the failure from the caller just as well and draws
    # no Violation. A broad `except Exception` is still caught, as
    # `broad_no_reraise`; the gap is a narrow handler. Closing it is a
    # detector change (plan 5) and moves the Benchmark, so it waits for a
    # rebuild; until then a reader of the code is the backstop.
    assert _c18(codebase_from_snippet(_parse_or("-1"))) == [("returns_default", "parse")]

    (tmp_path / "mod.py").write_text(_parse_or('float("-inf")'))
    assert _c18(load_codebase(tmp_path)) == []  # the dodge works, still measured

    (tmp_path / "mod.py").write_text(_parse_or('float("-inf")', caught="Exception"))
    assert _c18(load_codebase(tmp_path)) == [("broad_no_reraise", "parse")]


def _read_handled_by(name: str, body: str) -> str:
    return f"""\
def {name}(path):
    try:
        return open(path).read()
    except OSError:
        {body}
"""


def _judge_package(root, files: dict[str, str]):
    """The tree ``root/pkg`` holding exactly ``files`` (name -> source), judged."""
    package = root / "pkg"
    package.mkdir(parents=True, exist_ok=True)
    for stale in package.glob("*.py"):
        stale.unlink()
    for name, source in files.items():
        (package / name).write_text(source)
    return judge(root)


def test_compare_fixing_one_violation_and_adding_its_kind_elsewhere_is_a_known_residual(tmp_path):
    # ACCEPTED RESIDUAL: compare pairs a fixed Violation with a new one of the
    # same Commandment and reason as a Move, so a split, a rename or a move to
    # another file does not fail compare. The cost: fixing the empty handler
    # in a.py and adding one in b.py reads as that handler moving, nothing is
    # new, and `regressed` is False. The backstop: the kind's count did not
    # grow, and a Tablet that flags more is still worse (`worse_tablets`).
    before = _judge_package(
        tmp_path, {"a.py": _read_handled_by("load", "pass"), "b.py": _read_handled_by("save", "raise")}
    )
    after = _judge_package(
        tmp_path, {"a.py": _read_handled_by("load", "raise"), "b.py": _read_handled_by("save", "pass")}
    )
    delta = compare(before, after)
    assert [
        ((b.commandment, b.reason, b.file, b.symbol), (a.file, a.symbol)) for b, a in delta.moved
    ] == [((18, "empty_handler", "pkg/a.py", "load"), ("pkg/b.py", "save"))]
    assert delta.new == [] and delta.fixed == []
    assert delta.worse_tablets == []
    assert not delta.regressed  # the swap passes the gate


def _c33_application(codebase_from_files, service: str):
    found = DeadCode().detect(
        codebase_from_files({"app/__init__.py": "", "app/__main__.py": "import app.service\n",
                             "app/service.py": service}),
        C33Config(application=True),
    )
    return [(v.reason, v.symbol) for v in found]


def test_c33_privatizing_a_dead_public_name_gains_nothing(codebase_from_files):
    # CLOSED: in an Application, a public function nothing calls is
    # unused_public; renaming it private only changes the reason.
    assert _c33_application(codebase_from_files, "def report():\n    return 1\n") == [
        ("unused_public", "report")
    ]
    assert _c33_application(codebase_from_files, "def _report():\n    return 1\n") == [
        ("unused_private", "_report")
    ]


def test_c33_naming_a_dead_name_in_a_string_is_a_known_residual(codebase_from_files):
    # ACCEPTED RESIDUAL: a name written in a short string counts as a
    # reference, because `__all__`, `getattr(module, "name")` and a quoted
    # annotation are real uses #33 cannot tell from a decoy. So listing a
    # dead function in `__all__`, or in any string, clears unused_public (and
    # unused_private). The decoy is itself visible in review; a reader of the
    # code is the backstop.
    dead = "def report():\n    return 1\n"
    assert _c33_application(codebase_from_files, dead) == [("unused_public", "report")]
    assert _c33_application(codebase_from_files, dead + '\n__all__ = ["report"]\n') == []
    assert _c33_application(codebase_from_files, dead + '\nKEEP = "report"\n') == []


TINY_CLASS = '''
class Greeter:
    def __init__(self, name):
        self.name = name

    def greet(self, other):
        return "hi " + self.name + other
'''

FORWARDER = '''
    def welcome(self, other):
        return self.greet(other)
'''


def test_c30_a_forwarder_does_not_hide_a_tiny_class(codebase_from_snippet):
    # CLOSED: a second method that only forwards to the first made a TinyClass
    # look like a class of two methods, trading #30's whole-class Span for #3's
    # two-statement pass_through. The forwarder is not counted: #30 still
    # flags the class, and #3 charges the forwarder on top.
    def flagged(snippet):
        cb = codebase_from_snippet(snippet)
        found = [*PatternParsimony().detect(cb, C30Config()), *PassThrough().detect(cb, C3Config())]
        return sorted((v.commandment, v.reason, v.symbol) for v in found)

    assert flagged(TINY_CLASS) == [(30, "tiny_class", "Greeter")]
    assert flagged(TINY_CLASS + FORWARDER) == [(3, "pass_through", "Greeter.welcome"), (30, "tiny_class", "Greeter")]
