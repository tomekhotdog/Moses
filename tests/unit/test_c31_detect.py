"""#31 flags the class whose methods carry too much complexity between them;
its Span is the class, so every method inside it counts as flagged mass."""

from __future__ import annotations

from moses.commandments.c31_class_complexity import ClassComplexity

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
    found = ClassComplexity().detect(codebase, ClassComplexity.RuleConfig())
    assert [(v.symbol, v.reason, v.line, v.detail) for v in found] == [
        ("Heavy", "class_too_complex", 1, {"wmc": 24})
    ]
    assert found[0].end_line == 54


def test_same_named_methods_in_two_classes_do_not_collide(make_codebase):
    # The v2 rule keyed radon results by bare class name; this one does not.
    source = "class Heavy:\n" + BRANCHY
    codebase = make_codebase({"a.py": source, "b.py": "class Heavy:\n    def m0(self):\n        return 1\n"})
    found = ClassComplexity().detect(codebase, ClassComplexity.RuleConfig())
    assert [v.file for v in found] == ["a.py"]


def test_no_classes_with_methods_is_not_measured(make_codebase):
    codebase = make_codebase({"a.py": "class Empty:\n    X = 1\n"})
    assert ClassComplexity().detect(codebase, ClassComplexity.RuleConfig()) is None
