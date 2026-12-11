"""Commandment 8 — Dependency architecture.

Moses' first cross-file rule: the in-codebase import graph must stay a clean
DAG with modest coupling. Three detectors over the graph, each tagging its
violations with a reason:

- ``cycle``: modules in an import cycle (a Tarjan SCC with >1 member).
  Cycles force cross-module reasoning — no member can be understood alone.
- ``fan_out``: a module importing more than ``fanout_budget`` in-codebase
  modules; it knows too much of the system. For package ``__init__`` modules
  only cross-package edges count (aggregating your own subtree is packaging).
- ``god_module``: fan_in + fan_out above ``god_threshold`` AND fan_out at
  least ``god_min_fanout``. A true hub couples both directions; high fan-in
  alone is a *stable abstraction* (Martin, SAP) — models/base-style kernels
  are the healthy shape, not god modules.

A module can appear under several reasons. Curve: 100 - slope * (implicated
modules / all modules).

Score v3 (``detect``) reads a different graph and flags a different unit:

- Modules are named as Python imports them (``_import_graph.rooted_modules``),
  so absolute imports in a ``src/`` layout, or in a package judged on its own,
  are edges. Imports under ``if TYPE_CHECKING:`` are not: they never run.
  ``from pkg import mod`` reaches ``pkg.mod`` and does not also charge ``pkg``.
  An import put off into a function is still an edge: the two modules still
  need each other.
- The Span is the import statement, one Violation per statement and reason:
  for ``cycle`` each import of another member of the cycle (detail
  ``cycle_size``, ``imports``), for ``fan_out`` and ``god_module`` each import
  counted toward the fan-out (detail ``fan_out``, ``fan_in``). The design's
  rule is that a smell of a module spans the module, and that was measured
  first: with module-wide Spans #8 alone flagged 0.53 of requests, 0.45 of
  httpx, 0.68 of flask, 0.76 of fastapi and 0.70 of django, because one cycle
  or one busy module charges every statement in it. With import Spans the
  shares are 0.014, 0.007, 0.020, 0.016 and 0.026.
- ``None`` when the Codebase has one module or fewer.
"""

from __future__ import annotations

from dataclasses import dataclass

import ast

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp
from ._import_graph import (
    build_graph,
    cycles,
    is_package_file,
    module_files,
    package_names,
    rooted_imports,
    rooted_modules,
)
from .base import Commandment

NUMBER = 8
NAME = "Dependency architecture"


@dataclass(frozen=True)
class RuleConfig:
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 13 (p70 10, p90 18).
    fanout_budget: int = 13
    # Budget from the 80-repository Benchmark (2026-12-11): statement-weighted
    # 80th percentile of the pooled units, 24 (p70 18, p90 35).
    god_threshold: int = 24
    god_min_fanout: int = 3
    slope: float = 150.0


def _tangled_imports(codebase, config: RuleConfig) -> list[tuple[str, str, ast.stmt, dict]] | None:
    """(reason, module, import statement, detail) for every import that makes
    its module a member of a cycle, an over-importer or a hub, on the rooted
    ImportGraph; ``None`` when the Codebase has one module or fewer."""
    imports = rooted_imports(codebase)
    if len(imports) <= 1:
        return None
    modules = rooted_modules(codebase)
    graph = {m: set().union(*(targets for _node, targets in listed)) for m, listed in imports.items()}
    fan_in = {m: 0 for m in graph}
    for targets in graph.values():
        for target in targets:
            fan_in[target] += 1

    def outward(module: str) -> list[tuple[ast.stmt, set[str]]]:
        """The imports that count toward fan-out: all of them, except that a
        package gathering its own subtree is packaging, not coupling."""
        if not is_package_file(modules[module]):
            return imports[module]
        reached = [
            (node, {t for t in targets if not t.startswith(f"{module}.")})
            for node, targets in imports[module]
        ]
        return [(node, targets) for node, targets in reached if targets]

    found = []
    for scc in cycles(graph):
        for module in sorted(scc):
            for node, targets in imports[module]:
                if targets & scc:
                    detail = {"cycle_size": len(scc), "imports": sorted(targets & scc)}
                    found.append(("cycle", module, node, detail))
    for module in sorted(graph):
        reaching = outward(module)
        fan_out = len(set().union(*(targets for _node, targets in reaching)))
        if fan_out > config.fanout_budget:
            found.extend(("fan_out", module, node, {"fan_out": fan_out}) for node, _ in reaching)
        if fan_in[module] + fan_out > config.god_threshold and fan_out >= config.god_min_fanout:
            detail = {"fan_in": fan_in[module], "fan_out": fan_out}
            found.extend(("god_module", module, node, detail) for node, _ in reaching)
    return found


class DependencyArchitecture(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        graph = build_graph(codebase)
        if len(graph) <= 1:
            return self.not_measured()
        relpath_of = module_files(codebase)

        fan_in: dict[str, int] = {m: 0 for m in graph}
        for targets in graph.values():
            for target in targets:
                fan_in[target] += 1

        sccs = cycles(graph)
        # A package __init__ aggregating its OWN subtree is packaging, not
        # coupling — those edges don't count toward fan-out. Its cross-package
        # imports count like anyone else's, so a hub can't hide in an
        # __init__.py. Cycles still count everywhere.
        packages = package_names(codebase)

        def effective_fanout(m: str) -> int:
            if m not in packages:
                return len(graph[m])
            own = {t for t in graph[m] if t.startswith(f"{m}.")} if m else graph[m]
            return len(graph[m] - own)

        fanout_offenders = sorted(
            m for m in graph if effective_fanout(m) > config.fanout_budget
        )
        god_modules = sorted(
            m
            for m in graph
            if fan_in[m] + effective_fanout(m) > config.god_threshold
            and effective_fanout(m) >= config.god_min_fanout
        )

        implicated = set(fanout_offenders) | set(god_modules)
        for scc in sccs:
            implicated |= scc
        m = len(implicated) / len(graph)
        score = clamp(100 - config.slope * m)

        violations = []
        for scc in sccs:
            members = sorted(scc)
            violations.append(
                {
                    "file": relpath_of[members[0]],
                    "line": 1,
                    "function": "<cycle>",
                    "reason": "cycle",
                    "members": members,
                }
            )
        for module in fanout_offenders:
            violations.append(
                {
                    "file": relpath_of[module],
                    "line": 1,
                    "function": module,
                    "reason": "fan_out",
                    "fan_out": effective_fanout(module),
                }
            )
        for module in god_modules:
            violations.append(
                {
                    "file": relpath_of[module],
                    "line": 1,
                    "function": module,
                    "reason": "god_module",
                    "fan_in": fan_in[module],
                    "fan_out": effective_fanout(module),
                }
            )

        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 3),
            score_contribution=score,
            status="measured",
            detail={
                "modules": len(graph),
                "cycles": len(sccs),
                "implicated": len(implicated),
            },
            violations=violations[:50],
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        tangled = _tangled_imports(codebase, config)
        if tangled is None:
            return None
        modules = rooted_modules(codebase)
        return sorted(
            (
                Violation(
                    commandment=NUMBER,
                    reason=reason,
                    file=modules[module].relpath,
                    line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    detail=detail,
                )
                for reason, module, node, detail in tangled
            ),
            key=lambda v: (v.file, v.line, v.reason),
        )
