"""Adversarial regression tests: disguises that must NOT evade the referee."""

from __future__ import annotations

import ast

import pytest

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
from moses.commandments.c12_cognitive_complexity import cognitive_complexity
from moses.commandments.c14_shallow_nesting import _max_depth
from moses.commandments.c26_test_health import TestHealth, RuleConfig as C26Config
from moses.commandments.c28_program_to_interfaces import (
    ProgramToInterfaces,
    RuleConfig as C28Config,
)
from moses.config import Config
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
    result = PassThrough().evaluate(cb, C3Config())
    assert result.detail["pass_through"] == 1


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
    result = Layers().evaluate(cb, C4Config())
    assert result.detail["wrappers"] == 1


CLASSES_ONLY = '''
class Service:
    def handle(self, request, context, options, flags):
        return request
'''


def test_c05_measures_methods_not_just_top_level_functions(codebase_from_snippet):
    cb = codebase_from_snippet(CLASSES_ONLY)
    result = PullComplexityDown().evaluate(cb, C5Config())
    assert result.status == "measured"          # was not_measured before the fix
    assert result.detail["function_count"] == 1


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
    assert cognitive_complexity(fn) >= 1     # was 0 before the fix


def test_c14_match_adds_nesting_depth():
    fn = ast.parse(MATCH_HEAVY).body[0]
    assert _max_depth(fn) >= 1               # was 0 before the fix


EXCEPT_STAR = '''
def risky():
    try:
        pass
    except* ValueError:
        pass
'''


def test_c12_except_star_adds_complexity():
    fn = ast.parse(EXCEPT_STAR).body[0]
    assert cognitive_complexity(fn) >= 1


def test_c14_except_star_adds_nesting_depth():
    fn = ast.parse(EXCEPT_STAR).body[0]
    assert _max_depth(fn) >= 1


# --- Task 8 pins: CLOSED vectors and ACCEPTED RESIDUALS -----------------------
#
# CLOSED pins assert the referee catches the disguise. RESIDUAL pins assert the
# dodge WORKS — each names its backstop (the LLM Judge on the calibration
# corpus, or the Loop's measured-set invariant) so the gap stays a recorded
# decision rather than an oversight.


UNTESTED_SOURCE = '''
def business_logic(order):
    return order.total * 2
'''


def test_c26_cannot_be_dropped_from_denominator(codebase_from_snippet):
    # CLOSED: deleting your tests must never flip #26 to not_measured (which
    # would drop it from the Score denominator). Zero tests over live source
    # is MEASURED with score 0 — spec invariant 6.
    cb = codebase_from_snippet(UNTESTED_SOURCE)
    result = TestHealth().evaluate(cb, C26Config())
    assert result.status == "measured"
    assert result.score_contribution == 0.0


PADDED_TEST_FILE = "\n".join(
    f"def test_pad_{i}():\n" + "    assert True\n" * 20 for i in range(3)
)


def test_c26_padding_is_a_known_residual(codebase_from_files):
    # ACCEPTED RESIDUAL: dozens of tautological `assert True` lines max out
    # both the LOC-ratio and assertion-density signals. Deterministic AST
    # analysis cannot judge assertion *meaning*; the LLM Judge on the
    # calibration corpus is the backstop for test quality.
    cb = codebase_from_files(
        {"mod.py": UNTESTED_SOURCE, "test_mod.py": PADDED_TEST_FILE}
    )
    result = TestHealth().evaluate(cb, C26Config())
    assert result.status == "measured"
    # >= 90 (not == 100) tolerates future curve tuning while still failing
    # the moment the assert-density signal stops crediting tautologies.
    assert result.score_contribution >= 90.0  # the padding dodge works


def _tests_tablet(codebase):
    results, _violations = judge_tablets(codebase, Config())
    (tablet,) = [t for t in results if t.name == "Tests"]
    return tablet


IMPORT_EVERYTHING = "import mod\nimport other\n\n\ndef test_imports():\n    assert True\n"


def test_c26_detect_importing_every_module_is_a_known_residual(codebase_from_files):
    # ACCEPTED RESIDUAL (as for evaluate's padding): a test that imports every
    # module and asserts `True` clears untested_module. Whether an assertion
    # means anything is beyond AST analysis.
    cb = codebase_from_files({"mod.py": UNTESTED_SOURCE, "other.py": UNTESTED_SOURCE,
                              "test_mod.py": IMPORT_EVERYTHING})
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
    result = DependencyArchitecture().evaluate(cb, C8Config())
    cycle_violations = [v for v in result.violations if v["reason"] == "cycle"]
    assert len(cycle_violations) == 1
    assert cycle_violations[0]["members"] == ["p.a", "p.b"]


# NOTE: the __init__-hub pin (an __init__.py importing across a sibling
# package IS flagged fan_out; the packaging exemption covers own-subtree only)
# already lives in tests/unit/test_c08_dependency_architecture.py as
# test_init_hub_cannot_hide_cross_package_coupling.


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
    # import tracking; the LLM Judge is the backstop. The no-import-needed
    # disguise `builtins.eval(x)` IS caught (closed vector).
    for dodge in (ALIASED_EVAL_FROM_IMPORT, ALIASED_EVAL_MODULE_ALIAS):
        (tmp_path / "mod.py").write_text(dodge)
        result = CodeHygiene().evaluate(load_codebase(tmp_path), C7Config())
        assert not any(
            v["reason"] == "dangerous_construct" for v in result.violations
        )  # the alias dodge works

    (tmp_path / "mod.py").write_text(DIRECT_BUILTINS_EVAL)
    result = CodeHygiene().evaluate(load_codebase(tmp_path), C7Config())
    dangerous = [v for v in result.violations if v["reason"] == "dangerous_construct"]
    assert [v["function"] for v in dangerous] == ["builtins.eval"]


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
    # measured-with-violation to not_measured — the dodge works at rule level.
    # Backstops: C30 charges the deletion itself (lone/tiny class economics),
    # and the Loop's measured-set invariant (check_invariants.py accept)
    # rejects any Iteration whose measured set shrinks, blocking the
    # mid-campaign measured -> not_measured flip.
    cb = codebase_from_snippet(C28_WITH_CONTRACT)
    with_contract = ProgramToInterfaces().evaluate(cb, C28Config())
    assert with_contract.status == "measured"
    assert any(v["reason"] == "concrete_dependency" for v in with_contract.violations)

    (tmp_path / "mod.py").write_text(C28_CONTRACT_DELETED)
    deleted = ProgramToInterfaces().evaluate(load_codebase(tmp_path), C28Config())
    assert deleted.status == "not_measured"  # the deletion dodge works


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
    # Deterministic analysis cannot judge name *meaning*; the LLM Judge is the
    # backstop for naming semantics.
    cb = codebase_from_snippet(WIDE_SCOPE_TEMPLATE.format(name="x"))
    flagged = MeaningfulNames().evaluate(cb, C9Config())
    assert flagged.status == "measured"
    assert any(v["reason"] == "cryptic_name" for v in flagged.violations)

    (tmp_path / "mod.py").write_text(WIDE_SCOPE_TEMPLATE.format(name="xx"))
    dodged = MeaningfulNames().evaluate(load_codebase(tmp_path), C9Config())
    assert dodged.status == "measured"
    assert not any(v["reason"] == "cryptic_name" for v in dodged.violations)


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
    # mixed_synonyms while the rule stays measured. The LLM Judge is the
    # backstop for name semantics.
    cb = codebase_from_snippet(MIXED_VERBS)
    flagged = OneNamePerConcept().evaluate(cb, C10Config())
    assert flagged.status == "measured"
    assert any(v["reason"] == "mixed_synonyms" for v in flagged.violations)

    (tmp_path / "mod.py").write_text(OFF_CLUSTER_VERBS)
    dodged = OneNamePerConcept().evaluate(load_codebase(tmp_path), C10Config())
    assert dodged.status == "measured"  # still in the denominator
    assert dodged.violations == []


def test_c10_privatizing_drops_from_population(codebase_from_snippet):
    # ACCEPTED RESIDUAL: prefixing the offenders with `_` removes them from
    # the public-name population and flips #10 to not_measured. The Loop's
    # measured-set invariant is what blocks this mid-campaign: an Iteration
    # whose measured set shrinks is rejected by check_invariants.py accept.
    cb = codebase_from_snippet(PRIVATIZED_VERBS)
    result = OneNamePerConcept().evaluate(cb, C10Config())
    assert result.status == "not_measured"  # the privatizing dodge works
