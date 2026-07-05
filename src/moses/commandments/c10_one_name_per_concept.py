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
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import CommandmentResult
from ._ast_helpers import clamp, is_dunder, is_private, iter_functions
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
