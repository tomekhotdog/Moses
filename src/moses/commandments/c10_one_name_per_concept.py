"""Commandment 10 — One name per concept.

One verb per concept: a codebase that spells the same operation ``get_`` here
and ``fetch_`` there forces readers to wonder whether the difference means
something. The verb of a function is the first ``_``-segment of its name;
five curated synonym clusters are checked (get/fetch/retrieve,
create/make/build, delete/remove/destroy, find/search/lookup,
update/modify/change). Only public functions and methods of non-test files
count: not private, not a dunder, not nested in another function.

A cluster is mixed when two or more of its verbs are used. ``mixed_synonyms``
flags each function whose verb belongs to a mixed cluster and is not the
cluster's convention: the verb most of these functions use (on a tie, the
alphabetically first). The Span is the ``def`` statement (with its column),
the symbol the function, the detail ``verb`` and ``convention``. ``None``
when no verb of any cluster is used.

Known misses (accepted): the five clusters are a deterministic subset of an
open-ended synonym space, so renaming off-cluster (``fetch_`` ->
``acquire_``) or privatising (``_fetch_``) dodges the rule.
"""

from __future__ import annotations

from dataclasses import dataclass

from collections import Counter

from ..models import Violation
from ._ast_helpers import def_span, is_closure, is_dunder, is_private, iter_functions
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
    pass


class OneNamePerConcept(Commandment):
    number = NUMBER
    name = NAME
    RuleConfig = RuleConfig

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
