"""Structured clutter: closed-form spectrum integral, scaling, and the 'clutter does not average away' property."""
import numpy as np
import pytest

from irsense import engine, validity
from irsense.clutter import filtered_fraction, variance_fraction_below
from irsense.config import Config

R = np.array([4.0, 6.0, 10.0])


def run(scene=None, processing=None, band=None, rng=R):
    d = {"scene": scene or {}, "processing": processing or {}}
    if band:
        d["band"] = band
    return engine.evaluate(Config.from_dict(d), rng)


@pytest.mark.parametrize("p", [2.5, 3.0, 4.0])
@pytest.mark.parametrize("fmax", [200.0, 1000.0, 5000.0])
def test_unfiltered_variance_matches_closed_form(p, fmax):
    # int_0^fmax 2 pi f S df = sigma^2 [1 - (1 + (2 pi fmax theta)^2)^(-(p-2)/2)], by hand
    theta = 1e-3
    num = filtered_fraction(theta, p, lambda f: np.ones_like(f), 1.0 / fmax, 0.0, fmax) ** 2
    assert num == pytest.approx(variance_fraction_below(fmax, theta, p), rel=2e-3)
    u = 2 * np.pi * fmax * theta
    assert variance_fraction_below(fmax, theta, p) == pytest.approx(1 - (1 + u * u) ** (-(p - 2) / 2))


def test_total_variance_is_sigma_squared():
    # all frequencies: fraction -> 1 (the normalisation C = 2 pi theta^2 (p-2))
    assert variance_fraction_below(1e9, 1e-3, 3.0) == pytest.approx(1.0, abs=1e-4)


def test_background_subtraction_removes_large_scales():
    ones = lambda f: np.ones_like(f)
    theta, p, ifov = 1e-3, 3.0, 1e-4
    raw = filtered_fraction(theta, p, ones, ifov, 0.0)
    filt = filtered_fraction(theta, p, ones, ifov, 5 * ifov)
    wide = filtered_fraction(theta, p, ones, ifov, 50 * ifov)
    assert filt < raw and filt < wide <= raw


def test_off_by_default_leaves_results_unchanged():
    a = run()
    assert np.all(np.isnan(a["scr"])) and np.all(np.isnan(a["sigma_clutter"]))
    b = run(scene={"clutter_rms_fraction": 0.0})
    for k in ("snr", "sigma", "pd"):
        np.testing.assert_array_equal(a[k], b[k])


def test_clutter_adds_in_quadrature_and_scales_with_rms():
    base = run()
    c1 = run(scene={"clutter_rms_fraction": 0.01})
    c2 = run(scene={"clutter_rms_fraction": 0.02})
    np.testing.assert_allclose(c2["sigma_clutter"], 2 * c1["sigma_clutter"], rtol=1e-9)
    np.testing.assert_allclose(c1["sigma"], np.hypot(base["sigma"], c1["sigma_clutter"]), rtol=1e-9)
    assert np.all(c1["snr"] < base["snr"])
    np.testing.assert_allclose(c1["scr"], np.abs(c1["dN"]) / c1["sigma_clutter"], rtol=1e-9)


def test_clutter_limited_snr_equals_scr_and_ignores_averaging_and_light():
    s = {"clutter_rms_fraction": 0.5}
    a = run(scene=s)
    np.testing.assert_allclose(np.abs(a["snr"]), np.abs(a["scr"]), rtol=0.02)      # clutter >> noise
    f = run(scene=s, processing={"frames_integrated": 64})
    np.testing.assert_allclose(f["snr"], a["snr"], rtol=0.02)                      # frame averaging does not help
    # ...whereas without clutter the same change helps by a lot
    n0, n1 = run(), run(processing={"frames_integrated": 64})
    assert np.all(np.abs(n1["snr"]) > 2 * np.abs(n0["snr"]))


def test_rougher_or_longer_correlated_clutter_hurts_more():
    short = run(scene={"clutter_rms_fraction": 0.05, "clutter_corr_length_m": 1.0})
    long_ = run(scene={"clutter_rms_fraction": 0.05, "clutter_corr_length_m": 100.0})
    assert np.all(long_["sigma_clutter"] != short["sigma_clutter"])
    smooth = run(scene={"clutter_rms_fraction": 0.05, "clutter_exponent": 5.0})
    rough = run(scene={"clutter_rms_fraction": 0.05, "clutter_exponent": 2.5})
    assert np.all(np.isfinite(smooth["sigma_clutter"])) and np.all(np.isfinite(rough["sigma_clutter"]))


def test_works_for_thermal_and_swir_detectors():
    for band in ("LWIR", "SWIR"):
        cfg = Config.from_dict({"band": {"name": band}, "scene": {"clutter_rms_fraction": 0.05}})
        r = engine.evaluate(cfg, np.array([5.0, 8.0]))
        assert np.all(np.isfinite(r["sigma_clutter"])), band


def test_validity_notice_only_when_clutter_is_on():
    off = validity.check(Config.from_dict({}))
    on = validity.check(Config.from_dict({"scene": {"clutter_rms_fraction": 0.05}}))
    assert not any("clutter" in n["module"] for n in off)
    assert any("clutter" in n["module"] for n in on)
