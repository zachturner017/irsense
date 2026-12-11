"""Stage attribution of a change ("what changed" chip)."""
import numpy as np
import pytest

from irsense import attribution as at
from irsense import engine
from irsense.config import Config

LONG = {"platform": {"ranges": {"start_km": 2.0, "stop_km": 120.0, "num": 24}}}


@pytest.fixture(scope="module")
def base():
    return Config().with_overrides(LONG)


@pytest.mark.parametrize("ov", [{}, {"platform": {"mode": "fixed_depression", "depression_deg": 10.0}},
                                {"processing": {"detect_polarity": "cold"}, "site": {"local_hour": 3.0}}])
def test_parts_reproduce_engine_snr(base, ov):
    cfg = base.with_overrides(ov)
    res = engine.evaluate(cfg)
    ok = np.isfinite(res["snr"])
    p = at.parts(cfg, res.range_km[ok])
    np.testing.assert_allclose(at.snr(p), res["snr"][ok], rtol=1e-12)
    np.testing.assert_allclose(at.pd(p), res["pd"][ok], rtol=1e-12, atol=1e-15)


def test_identical_configs_attribute_nothing(base):
    a = at.attribute(base, base)
    assert a["separable"] and a["total"] == 0.0 and a["interaction"] == 0.0
    assert all(s["effect"] == 0.0 and not s["changed"] for s in a["stages"])


def test_threshold_change_is_all_threshold(base):
    new = base.with_overrides({"processing": {"pfa_per_pixel": 1e-8}})
    a = at.attribute(base, new)
    eff = {s["stage"]: s for s in a["stages"]}
    assert [s for s in eff if eff[s]["changed"]] == ["threshold"]
    assert eff["threshold"]["effect"] == pytest.approx(a["total"]) and a["total"] < 0
    assert a["interaction"] == pytest.approx(0.0, abs=1e-12)


def test_threshold_change_in_snr_margin_is_hand_computable():
    """Default sweep: Pd > 0.9 everywhere, so the metric is 20 log10(SNR/k) at the detail range;
    a Pfa change moves it by exactly 20 log10(k_old / k_new)."""
    from scipy.stats import norm
    old = Config()
    new = old.with_overrides({"processing": {"pfa_per_pixel": 1e-8}})
    a = at.attribute(old, new)
    assert a["metric"] == "snr_db"
    k0, k1 = norm.isf(old.processing.pfa_per_pixel / 2), norm.isf(1e-8 / 2)
    assert a["total"] == pytest.approx(20 * np.log10(k0 / k1), rel=1e-12)


def test_aperture_change_touches_only_blur_and_sensor(base):
    new = base.with_overrides({"optics": {"aperture_diameter_m": 0.15}})
    a = at.attribute(base, new)
    changed = {s["stage"] for s in a["stages"] if s["changed"]}
    assert changed == {"blur", "sensor"}
    assert a["total"] > 0
    assert sum(s["effect"] for s in a["stages"]) + a["interaction"] == pytest.approx(a["total"])


def test_visibility_change_is_mostly_transmission(base):
    new = base.with_overrides({"atmosphere": {"visibility_km": 5.0}})
    a = at.attribute(base, new)
    eff = {s["stage"]: s["effect"] for s in a["stages"]}
    assert eff["blur"] == 0.0 and eff["sensor"] == 0.0 and eff["threshold"] == 0.0
    assert abs(eff["transmission"]) > 0.8 * abs(a["total"])


def test_band_change_is_not_separable(base):
    a = at.attribute(base, base.with_overrides({"band": {"lambda_max_um": 4.8}}))
    assert not a["separable"] and "band" in a["reason"] and a["stages"] == []
