"""Commandment 8 — Dependency architecture.

Moses' first cross-file rule: the in-codebase import graph must stay a clean
DAG with modest coupling. Three detectors over the graph, each tagging its
violations with a reason:

- ``cycle``: modules in an import cycle (a Tarjan SCC with >1 member).
  Cycles force cross-module reasoning — no member can be understood alone.
- ``fan_out``: a module importing more than ``fanout_budget`` in-codebase
  modules; it knows too much of the system.
- ``god_module``: fan_in + fan_out above ``god_threshold`` AND fan_out at
  least ``god_min_fanout``. A true hub couples both directions; high fan-in
  alone is a *stable abstraction* (Martin, SAP) — models/base-style kernels
  are the healthy shape, not god modules.

A module can appear under several reasons. Curve: 100 - slope * (implicated
modules / all modules).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import CommandmentResult
from ._ast_helpers import clamp
from ._import_graph import build_graph, cycles, module_files, package_names
from .base import Commandment

NUMBER = 8
NAME = "Dependency architecture"


@dataclass(frozen=True)
class RuleConfig:
    fanout_budget: int = 8
    god_threshold: int = 12
    god_min_fanout: int = 3
    slope: float = 150.0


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
        # Package __init__ modules aggregate their own subtree by design —
        # that fan-out is packaging, not coupling, so they are exempt from
        # the fan_out/god checks. Cycles still count everywhere.
        packages = package_names(codebase)
        fanout_offenders = sorted(
            m for m in graph if m not in packages and len(graph[m]) > config.fanout_budget
        )
        god_modules = sorted(
            m
            for m in graph
            if m not in packages
            and fan_in[m] + len(graph[m]) > config.god_threshold
            and len(graph[m]) >= config.god_min_fanout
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
                    "fan_out": len(graph[module]),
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
                    "fan_out": len(graph[module]),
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
