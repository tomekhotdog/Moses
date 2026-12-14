"""Headroom: how far each unit judged against a cliff Budget is from it.

A cliff Budget is one whose crossing flips many Violations at once: one
statement fewer in a module on #1's depth Budget flags every function on its
surface. The cliffs are #1 ``shallow_module`` (a module's depth; steps in
statements), #2 ``high_coupling`` (a class's CBO; steps in imported names)
and #8 ``fan_out`` and ``god_module`` (a module's fan-out, and its fan-in
plus fan-out; steps in imported modules).

No detector is changed to measure it: each Commandment's own ``detect`` runs
on the source, as the Tablets run it, under the project's RuleConfig with
the Budget relaxed so that every unit is reported. A unit draws in that run
exactly the Violations it draws in a real one when it is over the Budget, so
their number is what flips, and its measure is read from their ``detail``.
Suppressed Violations are counted among them, as the strict Score counts
them.
"""

from __future__ import annotations

import ast
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

from .code_index import code_index
from .commandments import ALL_COMMANDMENTS
from .config import Config
from .loader import load_codebase

# #2 judges a class; the other cliffs judge a module.
_PER_CLASS = 2

# The RuleConfig fields that, so set, report every unit of the Commandment.
_RELAXED = {
    1: {"depth_budget": math.inf},
    2: {"floor": -1},
    8: {"fanout_budget": -1, "god_threshold": -1},
}

# reason: (how the measure reads, the unit of a step, whether the measure
# grows toward the Budget).
_READING = {
    "shallow_module": ("depth {:.2f}", "statement", False),
    "high_coupling": ("{} names", "name", True),
    "fan_out": ("fan-out {}", "module", True),
    "god_module": ("fan-in + fan-out {}", "module", True),
}


@dataclass(frozen=True)
class Edge:
    """A unit judged against a cliff Budget: its measure, the Budget, the
    ``steps`` of its measure that cross it, whether it is ``flagged`` now,
    and the Violations that flip when it crosses (``at_stake``). ``symbol``
    is the class, for #2; a module is the unit of the others."""

    commandment: int
    reason: str
    file: str
    symbol: str | None
    measure: float | int
    budget: float | int
    steps: int
    flagged: bool
    at_stake: int

    def line(self) -> str:
        """One line: ``#8 fan_out  pkg/app.py  fan-out 15, Budget 13  2 modules fewer clear 9``."""
        reads, unit, grows = _READING[self.reason]
        where = self.file if self.symbol is None else f"{self.file}::{self.symbol}"
        toward = "more" if grows != self.flagged else "fewer"
        flips = "clear" if self.flagged else "flags"
        step = f"{self.steps} {unit}{'' if self.steps == 1 else 's'} {toward} {flips} {self.at_stake}"
        return f"#{self.commandment} {self.reason}  {where}  {reads.format(self.measure)}, Budget {self.budget:g}  {step}"


def headroom(path: str | Path, config: Config | None = None) -> list[Edge]:
    """The Edges of the tree at ``path``: the cliffs not yet crossed first,
    then the units already flagged; each part nearest first, by steps, then
    the most Violations at stake. ``config`` defaults to the one the project
    declares (``Config.discover``); a disabled Commandment has none."""
    config = Config.discover(path) if config is None else config
    source = load_codebase(path, config).without_tests()
    edges = [
        edge
        for number in _RELAXED
        if config.is_enabled(number)
        for edge in _edges(number, source, config)
    ]
    return sorted(edges, key=lambda e: (e.flagged, e.steps, -e.at_stake, e.file, e.symbol or "", e.commandment, e.reason))


def _edges(number: int, codebase, config: Config) -> list[Edge]:
    """The Edges of Commandment ``number``: one per unit its relaxed run
    reports."""
    commandment = next(c for c in ALL_COMMANDMENTS if c.number == number)
    # As the Tablets choose it: the project's RuleConfig, else the default.
    rule = config.commandments.config_for(number) or commandment.RuleConfig()
    found = commandment.detect(codebase, replace(rule, **_RELAXED[number])) or []
    units: dict[tuple, list] = defaultdict(list)
    for violation, symbol in _units(number, found, codebase):
        if violation.reason in _READING:
            units[(number, violation.reason, violation.file, symbol)].append(violation)
    return [_edge(unit, drawn, rule) for unit, drawn in units.items()]


def _edge(unit: tuple, drawn: list, rule) -> Edge:
    """The Edge of ``unit`` (Commandment, reason, file, class), which drew
    the Violations ``drawn`` in the relaxed run."""
    measure, budget, steps, flagged = _MEASURES[unit[1]](drawn[0].detail, rule)
    return Edge(*unit, measure, budget, steps, flagged, len(drawn))


def _shallow(detail: dict, rule) -> tuple:
    """Flagged when statements / surface < Budget, that is when statements
    fall short of ⌈Budget · surface⌉, computed exactly."""
    need = math.ceil(Fraction(str(rule.depth_budget)) * detail["surface"])
    statements = detail["statements"]
    flagged = statements < need
    steps = need - statements if flagged else statements - need + 1
    return detail["depth"], rule.depth_budget, steps, flagged


def _over(measure: int, budget) -> tuple:
    """(steps, flagged) of a measure flagged when it is over ``budget``."""
    limit = math.floor(budget)
    flagged = measure > limit
    return (measure - limit if flagged else limit - measure + 1), flagged


def _coupled(detail: dict, rule) -> tuple:
    return (detail["cbo"], rule.floor, *_over(detail["cbo"], rule.floor))


def _fanned_out(detail: dict, rule) -> tuple:
    return (detail["fan_out"], rule.fanout_budget, *_over(detail["fan_out"], rule.fanout_budget))


def _hub(detail: dict, rule) -> tuple:
    """Fan-in plus fan-out over the threshold, with fan-out at least
    ``god_min_fanout``: a flagged hub also clears when its fan-out falls
    under that minimum."""
    measure = detail["fan_in"] + detail["fan_out"]
    steps, flagged = _over(measure, rule.god_threshold)
    under_minimum = detail["fan_out"] - rule.god_min_fanout + 1
    return measure, rule.god_threshold, min(steps, under_minimum) if flagged else steps, flagged


_MEASURES = {"shallow_module": _shallow, "high_coupling": _coupled, "fan_out": _fanned_out, "god_module": _hub}


def _units(number: int, found: list, codebase):
    """(Violation, class) pairs: the class that drew it for #2, else None."""
    if number != _PER_CLASS:
        return [(violation, None) for violation in found]
    classes = {
        source.relpath: {symbol for symbol, node in code_index(source).symbols if isinstance(node, ast.ClassDef)}
        for source in codebase.files
    }
    seen: Counter = Counter()
    pairs = []
    for violation in sorted(found, key=lambda v: (v.file, v.line, v.column, v.symbol, v.detail["cbo"])):
        site = (violation.file, violation.line, violation.column, violation.symbol)
        pairs.append((violation, _drawing_class(violation.symbol, classes[violation.file], seen[site])))
        seen[site] += 1
    return pairs


def _drawing_class(symbol: str, classes: set[str], nth: int) -> str:
    """The class whose coupling site at ``symbol`` this is: the innermost
    class around it. The header of a nested class is a site of the class
    itself and of the class around it, both drawn in the relaxed run: the
    first (the smaller CBO, the nested class's own) is the innermost class's,
    the second (``nth`` 1) the next one out."""
    parts = symbol.split(".")
    around = [name for name in (".".join(parts[:end]) for end in range(len(parts), 0, -1)) if name in classes]
    return around[nth]
