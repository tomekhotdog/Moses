"""A Clarity rule that judges one statement names it, line and column, so that
a smell in ``if ready: send(4)`` weighs the same before and after a formatter
puts the body on a line of its own. Lines alone would flag the header and its
body together on one line, and only one of them on two."""

from __future__ import annotations

import pytest

from moses.commandments.c05_pull_complexity_down import PullComplexityDown
from moses.commandments.c09_meaningful_names import MeaningfulNames
from moses.commandments.c10_one_name_per_concept import OneNamePerConcept
from moses.commandments.c23_narrow_scope import NarrowScope
from moses.commandments.c24_immutability import Immutability
from moses.commandments.c25_magic_numbers import NoMagicNumbers
from moses.commandments.c27_data_over_primitives import DataOverPrimitives
from moses.tablets import statement_share

_STEPS = "".join(f"    step{i} = work({i})\n" for i in range(11))

CASES = {
    "#5": (PullComplexityDown, "def ship(a, b, c, d): return a\n"),
    "#27": (DataOverPrimitives, "def ship(a) -> 'Order': return a\n"),
    "#10": (OneNamePerConcept, "def get_a(): return 1\ndef get_b(): return 1\ndef fetch_c(): return 1\n"),
    "#9 short": (MeaningfulNames, "def go(): return 1\n"),
    "#9 cryptic": (MeaningfulNames, "def f(a):\n    if a: t = 1\n" + _STEPS + "    return t\n"),
    "#23": (NarrowScope, "def f(a):\n    if a: total = 1\n" + _STEPS + "    return total\n"),
    "#24": (Immutability, "def f(a):\n    x = 1\n    if a: x = 2\n    return x\n"),
    "#25": (NoMagicNumbers, "def f(a, b):\n    if a == 4: b = a\n    return b\n"),
}


def _two_lines(source: str) -> str:
    """The same program with each one-line body on a line of its own."""
    out = []
    for line in source.splitlines():
        head, colon, body = line.partition(": ")
        if colon and head.lstrip().startswith(("def ", "if ")) and body:
            indent = line[: len(line) - len(line.lstrip())]
            out += [f"{head}:", f"{indent}    {body}"]
        else:
            out.append(line)
    return "\n".join(out) + "\n"


@pytest.mark.parametrize("case", list(CASES))
def test_a_statement_s_smell_weighs_the_same_on_one_line_or_two(make_codebase, case):
    rule_class, one_line = CASES[case]
    rule = rule_class()
    shares = []
    for source in (one_line, _two_lines(one_line)):
        codebase = make_codebase({"a.py": source})
        found = rule.detect(codebase, rule.RuleConfig())
        assert found, f"{case}: the fixture must hold the smell"
        shares.append(statement_share(found, codebase.files))
    assert shares[0] == pytest.approx(shares[1])
