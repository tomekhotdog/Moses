"""C27 over real fixture trees, and through the full engine run."""

from __future__ import annotations

from pathlib import Path

from moses.commandments.c27_data_over_primitives import DataOverPrimitives
from moses.config import Config
from moses.engine import run
from moses.loader import load_codebase
from moses.tablets import statement_share

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _share(name: str) -> float:
    codebase = load_codebase(FIXTURES / name)
    found = DataOverPrimitives().detect(codebase, DataOverPrimitives.RuleConfig())
    assert found is not None
    return statement_share(found, codebase.files)


def test_fixture_ranking():
    assert _share("well_modelled") < _share("primitive_heavy")


def test_engine_includes_c27_measured():
    verdict = run(FIXTURES / "well_modelled", Config())
    c27 = next(c for c in verdict.commandments if c["number"] == 27)
    assert (c27["status"], c27["tablet"]) == ("measured", "Clarity")
