"""Commandment 10 — One name per concept.

One verb per concept: a codebase that spells the same operation ``get_`` here
and ``fetch_`` there forces readers to wonder whether the difference means
something. Collect the first ``_``-segment of every public function/method
name in non-test files; for each curated synonym cluster, the cluster is
*present* when any of its verbs is used and *mixed* when two or more are.

Metric: mixed_clusters / present_clusters.
Curve: 100 - slope * ratio. not_measured when no cluster verb appears at all.

Gaming note (accepted residuals, pinned in test_adversarial_gaming.py): the
five clusters are a deterministic subset of an open-ended synonym space, so
renaming off-cluster (fetch_ -> acquire_) or privatizing (_fetch_) dodges the
rule; the LLM Judge is the backstop for name semantics.

Score v3 (``detect``) flags the functions instead of counting clusters:
``mixed_synonyms`` for each public function (not private, not a dunder, not
nested in another function) whose verb belongs to a mixed cluster and is not
the cluster's convention, the verb most public functions use (on a tie, the
alphabetically first). The Span is the ``def`` statement, the symbol the
function, the detail ``verb`` and ``convention``. ``None`` when no verb of
any cluster is used.
"""

from __future__ import annotations

from dataclasses import dataclass

from collections import Counter

from ..models import CommandmentResult, Violation
from ._ast_helpers import clamp, def_span, is_closure, is_dunder, is_private, iter_functions
from .base import Commandment

NUMBER = 10
NAME = "One name per concept"

_SYNONYM_CLUSTERS: tuple[frozenset[str], ...] = (
    frozenset({"get", "fetch", "retrieve"}),
    frozenset({"create", "make", "build"}),
    frozenset({"delete", "remove", "destroy"}),
    frozenset({"find", "search", "lookup"}),
    frozenset({"update", "modify", "change"}),
)


@dataclass(frozen=True)
class RuleConfig:
    slope: float = 100.0


class OneNamePerConcept(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

    def evaluate(self, codebase, config: RuleConfig) -> CommandmentResult:
        exemplars: dict[str, tuple[str, int]] = {}  # prefix -> (file, lineno)
        for f in iter_functions(codebase):
            if f.file.is_test:
                continue
            if is_private(f.name) or is_dunder(f.name):
                continue
            prefix = f.name.split("_")[0]
            if prefix not in exemplars:
                exemplars[prefix] = (f.file.relpath, f.lineno)

        prefixes = set(exemplars)
        present = 0
        mixed = 0
        violations = []
        for cluster in _SYNONYM_CLUSTERS:
            used = cluster & prefixes
            if not used:
                continue
            present += 1
            if len(used) >= 2:
                mixed += 1
                file, line = exemplars[min(used)]
                violations.append(
                    {
                        "file": file,
                        "line": line,
                        "function": "/".join(sorted(used)),
                        "reason": "mixed_synonyms",
                        "cluster": sorted(used),
                    }
                )

        if present == 0:
            return self.not_measured()

        m = mixed / present
        score = clamp(100 - config.slope * m)
        return CommandmentResult(
            number=NUMBER,
            name=NAME,
            metric=round(m, 3),
            score_contribution=score,
            status="measured",
            detail={"clusters_present": present, "clusters_mixed": mixed},
            violations=violations,
        )

    def detect(self, codebase, config: RuleConfig) -> list[Violation] | None:
        cluster_of = {verb: cluster for cluster in _SYNONYM_CLUSTERS for verb in cluster}
        named = [
            (f, f.name.split("_")[0])
            for f in iter_functions(codebase)
            if not (f.file.is_test or is_private(f.name) or is_dunder(f.name) or is_closure(f))
        ]
        named = [(f, verb) for f, verb in named if verb in cluster_of]
        if not named:
            return None
        uses = Counter(verb for _f, verb in named)
        found = []
        for f, verb in named:
            used = sorted(cluster_of[verb] & uses.keys())
            convention = min(used, key=lambda other: (-uses[other], other))
            if verb == convention:
                continue
            line, end_line = def_span(f.node)
            found.append(
                Violation(
                    commandment=NUMBER,
                    reason="mixed_synonyms",
                    file=f.file.relpath,
                    line=line,
                    end_line=end_line,
                    symbol=f.qualname or f.name,
                    detail={"verb": verb, "convention": convention},
                    column=f.node.col_offset,
                )
            )
        return sorted(found, key=lambda v: (v.file, v.line))
