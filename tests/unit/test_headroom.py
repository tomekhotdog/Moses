"""Headroom: how far each unit judged against a cliff Budget is from it.

A cliff Budget flips many Violations at once: one statement fewer in a module
sitting on #1's depth Budget flags every function on its surface. A pilot
had a module exactly there, and nothing showed it until a change crossed it.
Headroom names such units before a change does: the steps of the unit's own
measure to the Budget, and how many Violations flip when it is crossed. The
steps must agree with what `judge` then does, or the warning misleads."""

from __future__ import annotations

import textwrap

import pytest

from moses.engine import judge
from moses.headroom import Edge, headroom

# Five public functions of no parameter (surface 5) and 14 statements
# (4 assignments, 5 defs, 5 returns; the docstring does not count): depth
# 14/5 == 2.8, exactly #1's default Budget, so it is not flagged.
AT_BUDGET = '''\
"""Settlement."""
RATE = 1
FEE = 2
TAX = 3
CAP = 4


def a():
    return RATE


def b():
    return FEE


def c():
    return TAX


def d():
    return CAP


def e():
    return 0
'''

# One statement fewer: depth 13/5 == 2.6, under the Budget.
UNDER_BUDGET = AT_BUDGET.replace("CAP = 4\n", "").replace("return CAP", "return 4")

FAN_OUT = "from pkg import a\nfrom pkg import b\nfrom pkg import c\n"


def _tree(root, files: dict[str, str], toml: str | None = None):
    for relpath, text in files.items():
        path = root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    if toml is not None:
        (root / "moses.toml").write_text(toml, encoding="utf-8")
    return root


def _fan_out_tree(root, toml: str | None = None):
    return _tree(
        root,
        {"pkg/__init__.py": "", "pkg/a.py": "X = 1\n", "pkg/b.py": "X = 1\n", "pkg/c.py": "X = 1\n", "pkg/app.py": FAN_OUT},
        toml,
    )


def _edge(edges: list[Edge], reason: str, file: str, symbol: str | None = None) -> Edge:
    [edge] = [e for e in edges if e.reason == reason and e.file == file and e.symbol == symbol]
    return edge


def _flagged(root, commandment: int, file: str) -> int:
    return sum(1 for v in judge(root).violations if v.commandment == commandment and v.file == file)


def test_a_module_exactly_on_the_depth_budget_is_one_statement_from_flagging_its_whole_surface(tmp_path):
    # The pilot's case: nothing is flagged yet, and one statement fewer flags
    # every function a caller can reach.
    root = _tree(tmp_path / "p", {"pkg/settlement.py": AT_BUDGET})
    edge = _edge(headroom(root), "shallow_module", "pkg/settlement.py")
    assert (edge.commandment, edge.measure, edge.budget) == (1, 2.8, 2.8)
    assert (edge.steps, edge.flagged, edge.at_stake) == (1, False, 5)
    assert edge.line() == "#1 shallow_module  pkg/settlement.py  depth 2.80, Budget 2.8  1 statement fewer flags 5"


def test_a_flagged_fan_out_module_shows_the_imports_to_remove(tmp_path):
    root = _fan_out_tree(tmp_path / "p", toml="[rules.C8]\nfanout_budget = 1\n")
    edge = _edge(headroom(root), "fan_out", "pkg/app.py")
    assert (edge.commandment, edge.measure, edge.budget) == (8, 3, 1)
    assert (edge.steps, edge.flagged, edge.at_stake) == (2, True, 3)
    assert edge.line() == "#8 fan_out  pkg/app.py  fan-out 3, Budget 1  2 modules fewer clear 3"


def test_the_budget_the_project_configures_is_the_one_measured_against(tmp_path):
    # Headroom read against the default Budget would warn about a cliff the
    # project's own judge does not have.
    lower = _edge(headroom(_fan_out_tree(tmp_path / "low", "[rules.C8]\nfanout_budget = 1\n")), "fan_out", "pkg/app.py")
    higher = _edge(headroom(_fan_out_tree(tmp_path / "high", "[rules.C8]\nfanout_budget = 2\n")), "fan_out", "pkg/app.py")
    assert (lower.budget, lower.steps) == (1, 2)
    assert (higher.budget, higher.steps) == (2, 1)


def test_a_disabled_commandment_has_no_headroom(tmp_path):
    enabled = headroom(_fan_out_tree(tmp_path / "on"))
    disabled = headroom(_fan_out_tree(tmp_path / "off", toml="disable = [8]\n"))
    assert any(edge.commandment == 8 for edge in enabled)
    assert not any(edge.commandment == 8 for edge in disabled)


def test_a_hub_is_measured_by_fan_in_and_fan_out_together(tmp_path):
    root = _fan_out_tree(tmp_path / "p", toml="[rules.C8]\ngod_threshold = 5\n")
    edge = _edge(headroom(root), "god_module", "pkg/app.py")
    assert (edge.measure, edge.budget, edge.flagged) == (3, 5, False)
    assert (edge.steps, edge.at_stake) == (3, 3)  # 6 > 5 flags its three imports


def test_the_nearest_cliff_comes_first(tmp_path):
    # The list is read from the top: the unit one step from flipping must
    # not hide below units twenty steps away.
    root = _fan_out_tree(tmp_path / "p", toml="[rules.C8]\nfanout_budget = 1\n")
    _tree(root, {"pkg/settlement.py": AT_BUDGET})
    edges = headroom(root)
    assert [edge.steps for edge in edges if not edge.flagged] == sorted(
        edge.steps for edge in edges if not edge.flagged
    )
    assert len({edge.steps for edge in edges}) > 1
    assert (edges[0].reason, edges[0].file) == ("shallow_module", "pkg/settlement.py")


def test_cliffs_not_yet_crossed_come_before_flagged_units(tmp_path):
    # Headroom is for seeing a cliff before a change crosses it: a unit
    # already flagged is in the Verdict anyway, and must not crowd the units
    # one step from flipping out of the default list.
    root = _fan_out_tree(tmp_path / "p", toml="[rules.C8]\nfanout_budget = 1\n")
    _tree(root, {"pkg/settlement.py": AT_BUDGET})
    flags = [edge.flagged for edge in headroom(root)]
    assert True in flags and False in flags
    assert flags == sorted(flags)


NESTED = """\
from lib import Base, a, b, c


class Outer:
    def run(self):
        return a, b, c

    class Inner(Base):
        def go(self):
            return a
"""


def test_each_class_is_measured_on_its_own_coupling_sites(tmp_path):
    # The header of a nested class is a coupling site of both classes: each
    # class must count it once, or a class's Violations at stake are wrong.
    root = _tree(tmp_path / "p", {"pkg/model.py": NESTED})
    edges = headroom(root)
    outer = _edge(edges, "high_coupling", "pkg/model.py", "Outer")
    inner = _edge(edges, "high_coupling", "pkg/model.py", "Outer.Inner")
    assert (outer.measure, outer.at_stake) == (4, 2)  # `return a, b, c` and `class Inner(Base)`
    assert (inner.measure, inner.at_stake) == (2, 2)  # `class Inner(Base)` and `return a`
    assert outer.steps == 23 - 4 + 1 and not outer.flagged
    assert outer.line() == "#2 high_coupling  pkg/model.py::Outer  4 names, Budget 23  20 names more flags 2"


@pytest.mark.parametrize(
    ("source", "flagged_before"),
    [(AT_BUDGET, False), (UNDER_BUDGET, True)],
)
def test_crossing_the_steps_shown_flips_the_module_in_judge(tmp_path, source, flagged_before):
    # The steps are a promise about `judge`: crossing exactly that many
    # statements flips every Violation the module has at stake.
    root = _tree(tmp_path / "p", {"pkg/settlement.py": source})
    edge = _edge(headroom(root), "shallow_module", "pkg/settlement.py")
    assert edge.flagged is flagged_before
    assert _flagged(root, 1, "pkg/settlement.py") == (edge.at_stake if flagged_before else 0)
    statements = source.count("\n    return") + source.count("\ndef ") + source.count(" = ")
    target = statements + edge.steps if flagged_before else statements - edge.steps
    _tree(root, {"pkg/settlement.py": _with_statements(target)})
    assert _flagged(root, 1, "pkg/settlement.py") == (0 if flagged_before else edge.at_stake)


def test_crossing_the_fan_out_steps_shown_clears_the_module_in_judge(tmp_path):
    root = _fan_out_tree(tmp_path / "p", toml="[rules.C8]\nfanout_budget = 1\n")
    edge = _edge(headroom(root), "fan_out", "pkg/app.py")
    kept = FAN_OUT.splitlines()[: 3 - edge.steps]
    _tree(root, {"pkg/app.py": "\n".join(kept) + "\n"})
    assert not any(v.reason == "fan_out" and v.file == "pkg/app.py" for v in judge(root).violations)


def _with_statements(count: int) -> str:
    """The five-function module of ``AT_BUDGET`` with ``count`` statements:
    ten in its functions, the rest module-level assignments."""
    assignments = "".join(f"X{n} = {n}\n" for n in range(count - 10))
    functions = "".join(f"\n\ndef {name}():\n    return 0\n" for name in "abcde")
    return assignments + functions
