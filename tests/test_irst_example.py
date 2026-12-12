"""The IRST worked example (docs/IRST_EXAMPLE.md): an independent recomputation must agree with the program, and the
document must be the script's current output."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "irst_example.py"


@pytest.fixture(scope="module")
def ex():
    spec = importlib.util.spec_from_file_location("irst_example", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_hand_calculation_matches_the_program(ex):
    rows, _cfg, _meta = ex.compute()
    assert len(rows) >= 12
    for r in rows:
        assert r["hand"] == pytest.approx(r["program"], rel=r["rel"]), r["label"]


def test_the_case_is_informative(ex):
    rows, _c, _m = ex.compute()
    pd = {r["key"]: r for r in rows}["Pd"]["program"]
    assert 0.05 < pd < 0.95            # neither certain nor hopeless, so the Pd row actually tests the chain


def test_document_is_current(ex):
    assert ex.DOC.read_text() == ex.render(), "run: python scripts/irst_example.py"
