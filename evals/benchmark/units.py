"""The per-unit values behind every Budget, measured the way its detector
measures them, so that Budgets can be proposed without judging again.

A Budget is a ``RuleConfig`` field that a unit's value is compared with: a
function's statements, a class's WMC, a module's depth. For each one,
``measure_units`` lists every unit the detector judges, as a row
``[file, line, value, weight, cover]``:

- ``value``: what the detector compares with the Budget;
- ``weight``: the unit's size in statements, its weight in a percentile
  (Alves et al.); a unit that is a name weighs one, the statement binding it;
- ``cover``: what flagging the unit adds to its Commandment's FlaggedShare.
  On the Complexity Tablet, the indices of the FunctionMasses it flags; on
  every other Tablet, ``[start, stop)`` ranges of the statements its Spans
  touch, numbered in the order of ``statement_lines`` of its file, so that
  overlapping Spans are counted once, as ``statement_share`` counts them.

Most values are read from the detector itself, run with a Budget at which it
flags every unit it judges: its exemptions and its arithmetic are then the
detector's own. Units the detector reports with no Violation however low the
Budget (a class using no imported name, a module importing none of the
Codebase) are added with a value of 0.
"""

from __future__ import annotations

import ast
import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Callable, Iterator

from moses.commandments import (
    c01_deep_modules,
    c02_loose_coupling,
    c05_pull_complexity_down,
    c06_define_errors_out,
    c08_dependency_architecture,
    c09_meaningful_names,
    c11_small_functions,
    c13_few_parameters,
    c14_shallow_nesting,
    c23_narrow_scope,
    c27_data_over_primitives,
    c29_composition,
    c31_class_complexity,
    c32_defensive_noise,
)
from moses.commandments._ast_helpers import (
    class_header_span,
    is_dunder,
    is_private,
    iter_functions,
    own_lines,
    parse_file,
    statement_columns,
    statement_lines,
    walk_with_symbol,
)
from moses.commandments._class_index import ClassIndex
from moses.commandments._complexity import folded_functions, function_masses, statements
from moses.commandments._import_graph import rooted_imports, rooted_modules
from moses.models import Codebase, Violation
from moses.tablets import tablet_of

Cover = list  # FunctionMass indices, or [start, stop) statement ranges
Unit = tuple[str, int, float, int, Cover]  # relpath, line, value, weight, cover


@dataclass(frozen=True)
class Budget:
    rule: int
    field: str
    unit: str  # what one value is measured on
    flags: str  # how the detector compares a value with the Budget: ">", ">=" or "<"

    @property
    def key(self) -> str:
        return f"{self.rule}.{self.field}"

    @property
    def by_mass(self) -> bool:
        """On the Complexity Tablet a unit covers FunctionMasses, not statements."""
        return tablet_of(self.rule).by_mass

    def flagged(self, value: float, budget: float) -> bool:
        if self.flags == ">":
            return value > budget
        if self.flags == ">=":
            return value >= budget
        return value < budget


def share_at(budget: Budget, units: dict, value: float) -> float | None:
    """The Commandment's FlaggedShare in one repository had ``budget`` been
    ``value``, from its unit file alone; ``None`` when there is no
    population. Exact but for a Span lying wholly in comments, which
    ``statement_share`` charges by comment line and no Budget's Span does."""
    flagged = [row for row in units["budgets"].get(budget.key, ()) if budget.flagged(row[2], value)]
    if budget.by_mass:
        total = sum(units["masses"])
        hit = {index for row in flagged for index in row[4]}
        return sum(units["masses"][i] for i in hit) / total if total else None
    covered: dict[int, set[int]] = defaultdict(set)
    for row in flagged:
        for start, stop in row[4]:
            covered[row[0]].update(range(start, stop))
    total = units["statements"]
    return sum(len(statements) for statements in covered.values()) / total if total else None


class _Repository:
    """The source of one Codebase, indexed for the lookups every Budget needs."""

    def __init__(self, source: Codebase):
        self.codebase = source
        self.files = {f.relpath: f for f in source.files}
        masses = function_masses(source)
        self.masses = [m.mass for m in masses]
        lines: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for index, mass in enumerate(masses):
            lines[mass.file].extend((line, index) for line in mass.lines)
        self._mass_lines = {file: sorted(pairs) for file, pairs in lines.items()}
        self.function_size = {(f.file.relpath, f.lineno): statements(f.node) for f in iter_functions(source)}
        self._firsts: dict[str, list[int]] = {}
        self._lasts: dict[str, list[int]] = {}

    def masses_in(self, relpath: str, start: int, end: int) -> list[int]:
        """The FunctionMasses a Span flags: those with a ``def`` line in it."""
        pairs = self._mass_lines.get(relpath, [])
        low = bisect_left(pairs, (start, -1))
        high = bisect_right(pairs, (end, math.inf))
        return sorted({index for _line, index in pairs[low:high]})

    def span(self, relpath: str, line: int, end_line: int, column: int | None) -> list[int]:
        """``[start, stop)`` of the statements a Span flags, as
        ``statement_share`` finds them: the one statement a column names, or
        every statement the lines touch."""
        source = self.files[relpath]
        if relpath not in self._firsts:
            found = statement_lines(source)
            self._firsts[relpath] = [first for first, _last in found]
            self._lasts[relpath] = [last for _first, last in found]
        firsts, lasts = self._firsts[relpath], self._lasts[relpath]
        if column is not None:
            columns = statement_columns(source)
            for index in range(bisect_left(firsts, line), bisect_right(firsts, line)):
                if columns[index] == column:
                    return [index, index + 1]
        start = stop = bisect_left(lasts, line)
        while stop < len(firsts) and firsts[stop] <= end_line:
            stop += 1
        return [start, stop]

    def covered(self, v: Violation) -> list[int]:
        return self.span(v.file, v.line, v.end_line, v.column)

    def classes(self) -> Iterator[tuple[str, str, ast.ClassDef]]:
        """(relpath, qualified name, node) of every class, as #2 finds them."""
        for relpath, source in self.files.items():
            tree = parse_file(source)
            for symbol, node in walk_with_symbol(tree) if tree is not None else ():
                if isinstance(node, ast.ClassDef):
                    yield relpath, symbol, node

    def module_statements(self, relpath: str) -> int:
        return len(statement_lines(self.files[relpath]))


def _detected(detector, view: Codebase, reason: str, **fields) -> list[Violation]:
    found = detector.detect(view, replace(detector.RuleConfig(), **fields)) or []
    return [v for v in found if v.reason == reason]


def _per_function(detector, reason: str, field: str, detail: str, everything: int) -> Callable:
    """Units of a rule that flags one function at a time: one per Violation,
    with the detector's Budget set to ``everything``, where it flags every
    function it judges."""
    by_mass = tablet_of(detector.number).by_mass

    def extract(repo: _Repository) -> list[Unit]:
        units = []
        for v in _detected(detector, repo.codebase, reason, **{field: everything}):
            value = v.detail[detail]
            value = len(value) if isinstance(value, list) else value
            cover = repo.masses_in(v.file, v.line, v.end_line) if by_mass else [repo.covered(v)]
            units.append((v.file, v.line, value, repo.function_size[(v.file, v.line)], cover))
        return units

    return extract


def _per_module(found: list[Violation]) -> dict[str, list[Violation]]:
    by_file: dict[str, list[Violation]] = defaultdict(list)
    for v in found:
        by_file[v.file].append(v)
    return by_file


def _depth(detail: dict) -> float:
    """The depth the detector compared, not the rounded one it reports."""
    return detail["statements"] / detail["surface"]


def _deep_modules(repo: _Repository) -> list[Unit]:
    """#1: one unit per judged module: its depth, statements per unit of
    public surface; flagging it flags the ``def`` of each surface function."""
    found = _detected(c01_deep_modules.DeepModules(), repo.codebase, "shallow_module", depth_budget=math.inf)
    return [
        (file, 1, _depth(spans[0].detail), spans[0].detail["statements"], [repo.covered(v) for v in spans])
        for file, spans in sorted(_per_module(found).items())
    ]


def _coupling(repo: _Repository) -> list[Unit]:
    """#2: one unit per class: its CBO, the imported names it uses; flagging
    it flags the statements that use them."""
    units = []
    for relpath, symbol, node in repo.classes():
        imports = c02_loose_coupling._coupling_names(parse_file(repo.files[relpath]))
        cbo = len(c02_loose_coupling._referenced_imports(node, imports))
        cover = [
            repo.span(relpath, *own_lines(statement), statement.col_offset)
            for _scope, statement, _names in c02_loose_coupling._coupling_sites(node, symbol, imports)
        ]
        units.append((relpath, node.lineno, cbo, statements(node), cover))
    return sorted(units)


def _graph_modules(repo: _Repository) -> list[str] | None:
    """The relpath of every module #8 judges; ``None`` when it judges none."""
    imports = rooted_imports(repo.codebase)
    if len(imports) <= 1:
        return None
    modules = rooted_modules(repo.codebase)
    return sorted(modules[name].relpath for name in imports)


def _fan_out(repo: _Repository) -> list[Unit]:
    """#8: one unit per module: the modules it imports; flagging it flags its
    import statements. A module importing none of the Codebase reads 0."""
    modules = _graph_modules(repo) or []
    detector = c08_dependency_architecture.DependencyArchitecture()
    flagged = _per_module(_detected(detector, repo.codebase, "fan_out", fanout_budget=-1))
    return [
        (
            relpath,
            1,
            flagged[relpath][0].detail["fan_out"] if relpath in flagged else 0,
            repo.module_statements(relpath),
            [repo.covered(v) for v in flagged.get(relpath, ())],
        )
        for relpath in modules
    ]


def _god_module(repo: _Repository) -> list[Unit]:
    """#8: one unit per module importing at least ``god_min_fanout`` modules:
    its fan-in plus its fan-out."""
    detector = c08_dependency_architecture.DependencyArchitecture()
    flagged = _per_module(_detected(detector, repo.codebase, "god_module", god_threshold=-1))
    return [
        (
            relpath,
            1,
            found[0].detail["fan_in"] + found[0].detail["fan_out"],
            repo.module_statements(relpath),
            [repo.covered(v) for v in found],
        )
        for relpath, found in sorted(flagged.items())
    ]


def _public_names(repo: _Repository) -> list[Unit]:
    """#9: one unit per public name a module defines at its top: its length."""
    units = []
    for relpath, source in repo.files.items():
        tree = parse_file(source)
        for node in tree.body if tree is not None else ():
            if isinstance(node, c09_meaningful_names._DEFINITIONS) and not (
                is_private(node.name) or is_dunder(node.name)
            ):
                cover = repo.span(relpath, *own_lines(node), node.col_offset)
                units.append((relpath, node.lineno, len(node.name), 1, [cover]))
    return sorted(units)


def _one_letter_locals(repo: _Repository) -> list[Unit]:
    """#9: one unit per one-letter local: its live range in statements."""
    return sorted(
        (v.file, v.line, v.detail["live_range"], 1, [repo.covered(v)])
        for f in iter_functions(repo.codebase)
        for v in c09_meaningful_names._cryptic_names(f, -1)
    )


def _folded(repo: _Repository) -> list[Unit]:
    """#12: one unit per FoldedFunction: the larger of its cognitive and
    cyclomatic complexity; flagging it flags it and every helper folded in.
    Read from the folding itself, as the detector reads it: its Violations
    name a helper's function only by a name two functions may share."""
    units = []
    for relpath, source in repo.files.items():
        tree = parse_file(source)
        for function in folded_functions(tree) if tree is not None else ():
            nodes = [node for _name, node in function.members]
            weight = sum(statements(node) for node in nodes)
            cover = sorted(
                set().union(*(repo.masses_in(relpath, n.lineno, n.end_lineno or n.lineno) for n in nodes))
            )
            value = max(function.cognitive, function.cyclomatic)
            units.append((relpath, nodes[0].lineno, value, weight, cover))
    return sorted(units)


def _locals(repo: _Repository) -> list[Unit]:
    """#23: one unit per local: its live range (or first-read gap, as the
    default ``measure`` says) in statements."""
    config = replace(c23_narrow_scope.RuleConfig(), gap_budget=-1)
    measured = "live_range" if config.measure == "live_range" else "gap"
    return sorted(
        (v.file, v.line, v.detail[measured], 1, [repo.covered(v)])
        for f in iter_functions(repo.codebase)
        for v in c23_narrow_scope._far_locals(f, config)[1]
    )


def _inheritance(repo: _Repository) -> list[Unit]:
    """#29: one unit per class it judges: its depth of in-Codebase ancestors;
    flagging it flags the class statement."""
    index = ClassIndex.of(repo.codebase)
    depth = c29_composition._depths(index)
    units = []
    for entry in index.classes:
        if entry.nested or c29_composition._is_exception(index, entry.key):
            continue
        relpath = entry.source.relpath
        cover = repo.span(relpath, *class_header_span(entry.node, entry.source), None)
        units.append((relpath, entry.node.lineno, depth[entry.key], statements(entry.node), [cover]))
    return sorted(units)


def _class_complexity(repo: _Repository) -> list[Unit]:
    """#31: one unit per class with methods: its WMC; flagging it flags the
    FunctionMasses of its methods."""
    classes = {(relpath, node.lineno): node for relpath, _symbol, node in repo.classes()}
    found = _detected(c31_class_complexity.ClassComplexity(), repo.codebase, "class_too_complex", floor=-1)
    return sorted(
        (
            v.file,
            v.line,
            v.detail["wmc"],
            statements(classes[(v.file, v.line)]),
            repo.masses_in(v.file, v.line, v.end_line),
        )
        for v in found
    )


def _isinstance_ladders(repo: _Repository) -> list[Unit]:
    """#32: one unit per ``if`` chain: its arms that test ``isinstance``."""
    config = replace(c32_defensive_noise.RuleConfig(), ladder_budget=0)
    units = []
    for relpath, source in repo.files.items():
        tree = parse_file(source)
        for v in c32_defensive_noise._patterns(tree, relpath, config) if tree is not None else ():
            if v.reason == "isinstance_ladder":
                start, stop = repo.covered(v)
                units.append((relpath, v.line, v.detail["arms"], stop - start, [[start, stop]]))
    return sorted(units)


# (rule, field, flags, detector, reason, the detail holding the value, a Budget flagging everything)
_FUNCTIONS = [
    (5, "required_budget", ">", c05_pull_complexity_down.PullComplexityDown(), "too_many_required", "required", -1),
    (6, "raise_budget", ">=", c06_define_errors_out.DefineErrorsOut(), "wide_raise_surface", "raises", 0),
    (11, "statement_budget", ">", c11_small_functions.SmallFunctions(), "over_length", "statements", -1),
    (13, "violation_threshold", ">=", c13_few_parameters.FewParameters(), "too_many_parameters", "params", 0),
    (14, "violation_threshold", ">=", c14_shallow_nesting.ShallowNesting(), "too_deep", "depth", 0),
    (27, "primitive_budget", ">", c27_data_over_primitives.DataOverPrimitives(), "primitive_signature",
     "parameters", -1),
    (32, "try_budget", ">=", c32_defensive_noise.DefensiveNoise(), "try_heavy", "tries", 0),
]

BUDGETS: dict[str, tuple[Budget, Callable[[_Repository], list[Unit]]]] = {
    budget.key: (budget, extract)
    for budget, extract in sorted(
        [
            (Budget(1, "depth_budget", "module", "<"), _deep_modules),
            (Budget(2, "floor", "class", ">"), _coupling),
            (Budget(8, "fanout_budget", "module", ">"), _fan_out),
            (Budget(8, "god_threshold", "module", ">"), _god_module),
            (Budget(9, "min_public_name_len", "name", "<"), _public_names),
            (Budget(9, "live_range_budget", "local", ">"), _one_letter_locals),
            (Budget(12, "violation_threshold", "function", ">="), _folded),
            (Budget(23, "gap_budget", "local", ">"), _locals),
            (Budget(29, "budget", "class", ">"), _inheritance),
            (Budget(31, "floor", "class", ">"), _class_complexity),
            (Budget(32, "ladder_budget", "chain", ">="), _isinstance_ladders),
            *(
                (Budget(rule, field, "function", flags), _per_function(detector, reason, field, detail, everything))
                for rule, field, flags, detector, reason, detail, everything in _FUNCTIONS
            ),
        ],
        key=lambda pair: (pair[0].rule, pair[0].field),
    )
}


def measure_units(codebase: Codebase) -> dict:
    """Every Budget's units in the source of ``codebase`` (its tests aside,
    as every source Tablet sees it), with the populations shares divide by:
    its statements and its FunctionMasses."""
    repo = _Repository(codebase.without_tests())
    files: dict[str, int] = {}
    budgets = {
        key: [
            [files.setdefault(relpath, len(files)), line, value, weight, cover]
            for relpath, line, value, weight, cover in extract(repo)
        ]
        for key, (_budget, extract) in BUDGETS.items()
    }
    return {
        "statements": sum(len(statement_lines(f)) for f in repo.codebase.files),
        "masses": repo.masses,
        "files": list(files),
        "budgets": budgets,
    }
