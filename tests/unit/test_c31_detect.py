"""#31 flags the class whose methods carry too much complexity between them;
its Span is the class, so every method inside it counts as flagged mass."""

from __future__ import annotations

import pytest

from moses.commandments._complexity import function_masses
from moses.commandments.c31_class_complexity import ClassComplexity
from moses.tablets import mass_share

# The fixtures are sized to a floor of 20 WMC, so that they test how WMC is
# counted, whatever default the Benchmark sets.
FLOOR_20 = ClassComplexity.RuleConfig(floor=20.0)

BRANCHY = "".join(
    f"    def m{i}(self, a, b, c):\n"
    "        if a:\n            return 1\n"
    "        if b:\n            return 2\n"
    "        if c:\n            return 3\n"
    "        return 0\n\n"
    for i in range(6)
)


def test_complex_class_is_flagged_with_the_class_span(make_codebase):
    source = "class Heavy:\n" + BRANCHY + "class Light:\n    def m(self):\n        return 1\n"
    codebase = make_codebase({"a.py": source})
    found = ClassComplexity().detect(codebase, FLOOR_20)
    assert [(v.symbol, v.reason, v.line, v.detail) for v in found] == [
        ("Heavy", "class_too_complex", 1, {"wmc": 24})
    ]
    assert found[0].end_line == 54


def _one_liners(count: int, keyword: str = "def") -> str:
    return "class Wide:\n" + "".join(
        f"    {keyword} m{i}(self):\n        return {i}\n\n" for i in range(count)
    )


def test_the_floor_is_exclusive_and_configurable(make_codebase):
    rule = ClassComplexity()
    at_floor = make_codebase({"a.py": _one_liners(20)})
    above = make_codebase({"b.py": _one_liners(21, keyword="async def")})
    assert rule.detect(at_floor, FLOOR_20) == []
    assert [v.detail for v in rule.detect(above, FLOOR_20)] == [{"wmc": 21}]
    assert rule.detect(at_floor, ClassComplexity.RuleConfig(floor=19.0))


def test_a_closure_counts_toward_the_method_that_holds_it(make_codebase):
    # The retired v2 rule asked radon, which reported a method without its closures.
    closure = (
        "    def run(self, xs):\n"
        "        def pick(x, a, b, c):\n"
        "            if a:\n                return 1\n"
        "            if b:\n                return 2\n"
        "            if c:\n                return 3\n"
        "            return x\n"
        "        return [pick(x, 1, 2, 3) for x in xs]\n\n"
    )
    codebase = make_codebase({"a.py": _one_liners(16) + closure})
    found = ClassComplexity().detect(codebase, FLOOR_20)
    assert [v.detail for v in found] == [{"wmc": 16 + 5}]


def test_a_flagged_class_flags_the_mass_of_all_its_methods(make_codebase):
    source = "class Heavy:\n" + BRANCHY + "def free(a):\n    if a:\n        return 1\n    return 2\n"
    codebase = make_codebase({"a.py": source})
    found = ClassComplexity().detect(codebase, FLOOR_20)
    masses = function_masses(codebase)
    in_class = sum(m.mass for m in masses if m.lines[0] < found[0].end_line)
    assert mass_share(found, masses) == pytest.approx(in_class / sum(m.mass for m in masses))
    assert 0.0 < mass_share(found, masses) < 1.0


def test_a_nested_class_is_judged_on_its_own_methods(make_codebase):
    inner = "    class Inner:\n" + BRANCHY.replace("    ", "        ")
    codebase = make_codebase({"a.py": "class Outer:\n    def m(self):\n        return 1\n\n" + inner})
    found = ClassComplexity().detect(codebase, FLOOR_20)
    assert [(v.symbol, v.detail) for v in found] == [("Inner", {"wmc": 24})]


def test_no_classes_with_methods_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "class Empty:\n    X = 1\n"})
    assert ClassComplexity().detect(codebase, ClassComplexity.RuleConfig()) is None
