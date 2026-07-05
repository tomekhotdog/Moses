"""C8 dependency architecture: cycles, fan-out, and god modules cost points."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c08_dependency_architecture import DependencyArchitecture, RuleConfig
from moses.models import Codebase, SourceFile


def _cb(files: dict[str, str]) -> Codebase:
    return Codebase(
        root=Path("."),
        files=[SourceFile(path=Path(rel), relpath=rel, text=text) for rel, text in files.items()],
    )


def test_cycle_scores_below_acyclic():
    cyclic = DependencyArchitecture().evaluate(
        _cb({"a.py": "import b\n", "b.py": "import c\n", "c.py": "import a\n"}), RuleConfig()
    )
    acyclic = DependencyArchitecture().evaluate(
        _cb({"a.py": "import b\n", "b.py": "import c\n", "c.py": "X = 1\n"}), RuleConfig()
    )
    assert cyclic.status == acyclic.status == "measured"
    assert cyclic.score_contribution < acyclic.score_contribution
    cycle_violations = [v for v in cyclic.violations if v["reason"] == "cycle"]
    assert len(cycle_violations) == 1
    assert cycle_violations[0]["members"] == ["a", "b", "c"]
    assert acyclic.violations == []


def test_single_module_not_measured():
    r = DependencyArchitecture().evaluate(_cb({"only.py": "import os\n"}), RuleConfig())
    assert r.status == "not_measured"


def test_god_module_flagged():
    # hub: imported by 6 modules, imports 7 others -> fan_in + fan_out = 13 > 12
    files = {"hub.py": "".join(f"import h{i}\n" for i in range(7))}
    files |= {f"h{i}.py": "X = 1\n" for i in range(7)}
    files |= {f"u{i}.py": "import hub\n" for i in range(6)}
    r = DependencyArchitecture().evaluate(_cb(files), RuleConfig(god_threshold=12))
    gods = [v for v in r.violations if v["reason"] == "god_module"]
    assert [v["function"] for v in gods] == ["hub"]
    assert gods[0]["fan_in"] == 6
    assert gods[0]["fan_out"] == 7
    assert gods[0]["file"] == "hub.py"


def test_fanout_flagged():
    # hub imports 9 modules with fanout_budget=8 -> fan_out violation
    files = {"hub.py": "".join(f"import h{i}\n" for i in range(9))}
    files |= {f"h{i}.py": "X = 1\n" for i in range(9)}
    r = DependencyArchitecture().evaluate(_cb(files), RuleConfig(fanout_budget=8))
    fanouts = [v for v in r.violations if v["reason"] == "fan_out"]
    assert [v["function"] for v in fanouts] == ["hub"]
    assert fanouts[0]["fan_out"] == 9
    # 9 fan_out + 0 fan_in stays under the god threshold
    assert not any(v["reason"] == "god_module" for v in r.violations)
    assert r.score_contribution < 100


def test_stable_abstraction_is_not_a_god_module():
    # High fan-in with near-zero fan-out is Martin's stable abstraction (a
    # models/base-style kernel) — the healthy shape, not a hub. The god check
    # requires god_min_fanout in the OUT direction too.
    files = {"kernel.py": "X = 1\n"}
    files |= {f"u{i}.py": "import kernel\n" for i in range(14)}
    r = DependencyArchitecture().evaluate(_cb(files), RuleConfig(god_threshold=12))
    assert not any(v["reason"] == "god_module" for v in r.violations)


def test_package_init_exempt_from_fanout_but_not_cycles():
    # A registry __init__ aggregating its subtree is packaging, not coupling.
    files = {"pkg/__init__.py": "".join(f"from .m{i} import X{i}\n" for i in range(10))}
    files |= {f"pkg/m{i}.py": f"X{i} = 1\n" for i in range(10)}
    r = DependencyArchitecture().evaluate(_cb(files), RuleConfig(fanout_budget=8))
    assert not any(v["reason"] in ("fan_out", "god_module") for v in r.violations)
    # ...but a cycle through the __init__ still counts.
    cyc = {
        "pkg/__init__.py": "from .a import X\n",
        "pkg/a.py": "import pkg\nX = 1\n",
    }
    rc = DependencyArchitecture().evaluate(_cb(cyc), RuleConfig())
    assert any(v["reason"] == "cycle" for v in rc.violations)


def test_init_hub_cannot_hide_cross_package_coupling():
    # Closing the gaming vector from the Task 3 quality review: an __init__
    # importing ACROSS packages is a hub like any other module — only
    # own-subtree aggregation is exempt.
    files = {"hub/__init__.py": "".join(f"from other.m{i} import X{i}\n" for i in range(10))}
    files |= {"other/__init__.py": ""}
    files |= {f"other/m{i}.py": f"X{i} = 1\n" for i in range(10)}
    r = DependencyArchitecture().evaluate(_cb(files), RuleConfig(fanout_budget=8))
    fanouts = [v for v in r.violations if v["reason"] == "fan_out"]
    assert [v["function"] for v in fanouts] == ["hub"]
    assert fanouts[0]["fan_out"] == 10
