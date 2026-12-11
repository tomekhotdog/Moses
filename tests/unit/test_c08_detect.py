"""#8 flags the modules that tangle the ImportGraph: members of an import
cycle, modules that import too much of the system, and hubs coupled in both
directions. None of them can be understood, tested or moved alone."""

from __future__ import annotations

from moses.commandments.c08_dependency_architecture import DependencyArchitecture, RuleConfig


def _detect(make_codebase, files, config=RuleConfig()):
    return DependencyArchitecture().detect(make_codebase(files), config)


# The fan-out and hub fixtures are sized to these Budgets, so that they test
# how the rule counts, whatever defaults the Benchmark sets.
SMALL = RuleConfig(fanout_budget=8, god_threshold=12)


def _implicated(found):
    return sorted({(v.reason, v.file) for v in found})


def test_every_member_of_an_import_cycle_is_flagged_and_names_the_others(make_codebase):
    found = _detect(make_codebase, {
        "a.py": "import b\n",
        "b.py": "import c\n",
        "c.py": "import a\n",
        "d.py": "import a\n",  # depends on the cycle, is not in it
    })
    assert _implicated(found) == [("cycle", "a.py"), ("cycle", "b.py"), ("cycle", "c.py")]
    assert [v.detail for v in found] == [
        {"cycle_size": 3, "imports": ["b"]},
        {"cycle_size": 3, "imports": ["c"]},
        {"cycle_size": 3, "imports": ["a"]},
    ]
    assert all(v.symbol == "" for v in found)


def test_the_span_is_the_import_that_does_it_not_the_module(make_codebase):
    # A module in a cycle is not bad from top to bottom: charging it whole put
    # more than half of four of the five Benchmark repositories under #8.
    found = _detect(make_codebase, {
        "a.py": """
            import os
            from b import (
                g,
            )
            import c

            def f():
                import b
                return g()
        """,
        "b.py": "import a\n",
        "c.py": "X = 1\n",
    })
    assert [(v.reason, v.file, v.line, v.end_line) for v in found] == [
        ("cycle", "a.py", 2, 4),
        ("cycle", "a.py", 8, 8),  # an import put off into a function still ties the two
        ("cycle", "b.py", 1, 1),
    ]


def test_fan_out_spans_every_import_of_another_module_of_the_codebase(make_codebase):
    files = _hub(9)
    files["hub.py"] = "import os\n" + files["hub.py"] + "import json\n"
    found = _detect(make_codebase, files, SMALL)
    assert [(v.reason, v.line, v.end_line) for v in found] == [("fan_out", n, n) for n in range(2, 11)]


def test_a_cycle_through_absolute_imports_in_a_src_layout_is_seen(make_codebase):
    # v2 names these modules src.pkg.a and src.pkg.b and resolves neither import.
    files = {
        "src/pkg/__init__.py": "",
        "src/pkg/a.py": "from pkg.b import g\n\ndef f():\n    return g()\n",
        "src/pkg/b.py": "from pkg import a\n\ndef g():\n    return a.f()\n",
    }
    found = _detect(make_codebase, files)
    assert _implicated(found) == [("cycle", "src/pkg/a.py"), ("cycle", "src/pkg/b.py")]
    v2 = DependencyArchitecture().evaluate(make_codebase(files), RuleConfig())
    assert v2.violations == []


def test_an_import_for_the_type_checker_does_not_close_a_cycle(make_codebase):
    guarded = {
        "a.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import b\n",
        "b.py": "import a\n",
    }
    assert _detect(make_codebase, guarded) == []
    unguarded = dict(guarded, **{"a.py": "import b\n"})
    assert _implicated(_detect(make_codebase, unguarded)) == [("cycle", "a.py"), ("cycle", "b.py")]


def _hub(imports: int, importers: int = 0) -> dict[str, str]:
    files = {"hub.py": "".join(f"import h{i}\n" for i in range(imports))}
    files |= {f"h{i}.py": "X = 1\n" for i in range(imports)}
    files |= {f"u{i}.py": "import hub\n" for i in range(importers)}
    return files


def test_a_module_importing_more_modules_than_the_budget_is_flagged(make_codebase):
    assert _detect(make_codebase, _hub(8), SMALL) == []  # at the Budget
    found = _detect(make_codebase, _hub(9), SMALL)
    assert _implicated(found) == [("fan_out", "hub.py")]
    assert all(v.detail == {"fan_out": 9} for v in found)
    assert _implicated(_detect(make_codebase, _hub(8), RuleConfig(fanout_budget=7))) == [
        ("fan_out", "hub.py")
    ]


def test_a_package_gathering_its_own_modules_is_packaging_not_fan_out(make_codebase):
    inside = {f"pkg/m{i}.py": "X = 1\n" for i in range(9)}
    gathering = {"pkg/__init__.py": "".join(f"from . import m{i}\n" for i in range(9)), **inside}
    assert _detect(make_codebase, gathering, SMALL) == []
    outside = {f"other/m{i}.py": "X = 1\n" for i in range(9)} | {"other/__init__.py": ""}
    reaching_out = {
        "pkg/__init__.py": "".join(f"from other import m{i}\n" for i in range(9)),
        **inside,
        **outside,
    }
    assert _implicated(_detect(make_codebase, reaching_out, SMALL)) == [("fan_out", "pkg/__init__.py")]


def test_a_hub_coupled_in_both_directions_is_a_god_module(make_codebase):
    found = _detect(make_codebase, _hub(imports=7, importers=6), SMALL)  # 7 + 6 > 12
    assert _implicated(found) == [("god_module", "hub.py")]
    assert all(v.detail == {"fan_in": 6, "fan_out": 7} for v in found)


def test_a_module_everything_imports_is_a_kernel_not_a_god_module(make_codebase):
    # High fan-in alone is a stable abstraction: models.py, base.py.
    assert _detect(make_codebase, _hub(imports=2, importers=20), SMALL) == []
    assert _detect(make_codebase, _hub(imports=3, importers=20), SMALL) != []  # fan-out of 3 makes it a hub


def test_a_codebase_of_one_module_has_no_architecture_to_judge(make_codebase):
    assert _detect(make_codebase, {"only.py": "import os\n"}) is None
    assert _detect(make_codebase, {"a.py": "import os\n", "b.py": ""}) == []
