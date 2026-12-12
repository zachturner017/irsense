"""Golden-result regression: the three example configs must reproduce the snapshots taken on the
pre-refactor engine (``scripts/make_golden.py``) to 1e-6 relative.

Values are compared element-wise with rtol = 1e-6.  An absolute floor of 1e-9 x the largest
magnitude in the same array keeps elements that sit at (numerical) zero from failing on
round-off alone; it is far below anything a plot or report can show.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from irsense.config import Config
from irsense.performance import Scenario

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from make_golden import CONFIGS, scenario_configs  # noqa: E402

RTOL = 1e-6


def _arr(x):
    return np.array([np.nan if v is None else v for v in x], dtype=float)


def _close(got, want, what):
    got, want = np.asarray(got, float), np.asarray(want, float)
    assert got.shape == want.shape, what
    assert np.array_equal(np.isnan(got), np.isnan(want)), f"{what}: NaN pattern changed"
    m = ~np.isnan(want)
    floor = 1e-9 * (np.max(np.abs(want[m])) if m.any() else 0.0)
    np.testing.assert_allclose(got[m], want[m], rtol=RTOL, atol=floor, err_msg=what)


@pytest.fixture
def phase0_model():
    """The goldens in tests/golden/ were taken with the Phase 0 LOWTRAN7-fitted band model."""
    from irsense import atmosphere as atm
    with atm.use_band_model(atm.LOWTRAN7_BAND_MODEL_FILE):
        yield


@pytest.fixture
def shipped_model():
    yield


@pytest.mark.parametrize("model,gdir", [("phase0_model", "golden"), ("shipped_model", "golden_lblrtm")])
@pytest.mark.parametrize("name", CONFIGS)
def test_golden(name, model, gdir, request):
    request.getfixturevalue(model)
    golden = json.loads((ROOT / "tests" / gdir / f"{name}.json").read_text())
    cfgs = scenario_configs(Config.from_yaml(ROOT / "configs" / f"{name}.yaml"))
    assert set(cfgs) == set(golden)
    for scen, c in cfgs.items():
        g = golden[scen]
        res = Scenario(c).evaluate()
        _close(res.range_km, _arr(g["range_km"]), f"{name}/{scen}/range_km")
        for k, v in g["data"].items():          # every golden key must still exist; new keys are allowed
            _close(res.data[k], _arr(v), f"{name}/{scen}/data/{k}")
        for k, v in g["fom"].items():
            _close([res.fom[k]], _arr([v]), f"{name}/{scen}/fom/{k}")
        for k, v in g["meta"].items():
            if isinstance(v, str):
                assert res.meta[k] == v
            else:
                _close([res.meta[k]], _arr([v]), f"{name}/{scen}/meta/{k}")


def test_band_model_switch_restores_the_default_and_changes_nothing_while_files_agree():
    from irsense import atmosphere as atm
    from irsense import propagation
    before = propagation.band_model().p["ka"].copy()
    with atm.use_band_model(atm.LOWTRAN7_BAND_MODEL_FILE):
        assert atm.BAND_MODEL_FILE == atm.LOWTRAN7_BAND_MODEL_FILE
    assert atm.BAND_MODEL_FILE == "molecular_band_model.npz"
    np.testing.assert_array_equal(propagation.band_model().p["ka"], before)
