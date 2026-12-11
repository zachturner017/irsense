"""Uncertainty ensemble and the sensor-stage perturbation hook."""
import numpy as np
import pytest

from irsense import engine, uncertainty
from irsense.config import Config
from irsense.engine import Perturbation

LONG = Config().with_overrides({"platform": {"ranges": {"start_km": 2.0, "stop_km": 120.0, "num": 16}}})


def test_zero_perturbation_is_bit_identical():
    a = engine.evaluate(LONG)
    b = engine.evaluate(LONG, perturb=Perturbation())
    for k in a.data:
        np.testing.assert_array_equal(a.data[k], b.data[k])


def test_turbulence_scale_moves_r0_by_the_fried_power():
    """r0 = (0.423 k^2 I)^(-3/5): scaling the path integral I by s scales r0 by s^(-3/5)."""
    a = engine.evaluate(LONG)
    b = engine.evaluate(LONG, perturb=Perturbation(turb_scale=8.0))
    ok = np.isfinite(a["r0_m"])                              # ranges shorter than the altitude are NaN
    assert ok.sum() > 5
    np.testing.assert_allclose(b["r0_m"][ok] / a["r0_m"][ok], 8.0 ** (-0.6), rtol=1e-12)


def test_temperature_offsets_reach_the_radiance():
    a = engine.evaluate(LONG)
    b = engine.evaluate(LONG, perturb=Perturbation(dT_bg_k=-1.0, dT_tg_k=2.0))
    assert b.meta["T_bg_K"] == pytest.approx(a.meta["T_bg_K"] - 1.0)
    assert b.meta["T_tg_K"] == pytest.approx(a.meta["T_tg_K"] + 2.0)
    ok = np.isfinite(a["dT_app_K"])
    assert np.all(b["dT_app_K"][ok] > a["dT_app_K"][ok])  # 3 K more contrast at every range


def test_emissivity_offset_changes_only_surface_radiance():
    a = engine.evaluate(LONG)
    b = engine.evaluate(LONG, perturb=Perturbation(d_eps_tg=-0.05))
    np.testing.assert_array_equal(a["tau_band"], b["tau_band"])
    np.testing.assert_array_equal(a["Lpath_band"], b["Lpath_band"])
    assert not np.allclose(a["dL_app"], b["dL_app"])


def test_design_is_a_latin_hypercube_with_stratified_visibility():
    d = uncertainty.members(12, **{k: v for k, v in uncertainty.DEFAULTS.items() if k != "n"})
    for f in ("dT_bg_k", "dT_tg_k", "d_eps_bg", "d_eps_tg"):
        x = np.array([m["perturb"].__dict__[f] for m in d])
        span = uncertainty.DEFAULTS["dT_k"] if f.startswith("dT") else uncertainty.DEFAULTS["d_eps"]
        strata = np.floor((x / span + 1) / 2 * 12).astype(int)
        assert sorted(strata) == list(range(12)), f       # one member per twelfth of the span
    v = [m["vis_factor"] for m in d]
    assert sorted(set(v)) == pytest.approx([1 / 1.5, 1.0, 1.5]) and all(v.count(x) == 4 for x in set(v))


def test_ensemble_with_zero_spans_collapses_to_nominal():
    e = uncertainty.ensemble(LONG, n=4, dT_k=0.0, d_eps=0.0, vis_factor=1.0, cn2_factor=1.0)
    np.testing.assert_allclose(e["pd_min"], e["pd_max"], rtol=0, atol=0)
    np.testing.assert_allclose(e["pd_median"], engine.evaluate(LONG)["pd"], rtol=1e-12)


def test_ensemble_spread_and_nominal():
    e = uncertainty.ensemble(LONG, n=8)
    ok = np.isfinite(e["pd_min"])
    assert np.all(e["pd_min"][ok] <= e["pd_median"][ok]) and np.all(e["pd_median"][ok] <= e["pd_max"][ok])
    assert np.any(e["pd_max"][ok] - e["pd_min"][ok] > 0.05)
    np.testing.assert_array_equal(e["pd_nominal"], engine.evaluate(LONG)["pd"])
    h = e["headline"]["range_pd90"]
    assert h["n_within"] + h["n_beyond"] + h["n_never"] == 8
    with pytest.raises(ValueError):
        uncertainty.ensemble(LONG, n=uncertainty.MAX_MEMBERS + 1)
