"""IRST page physics: hand-computable checks of each step of the point-source chain."""
import numpy as np
import pytest
from scipy.stats import norm

from irsense import irst
from irsense.irst_config import IrstConfig, irst_control_schema
from irsense.radiometry import make_grid, planck_nu


def test_inverse_square_law():
    g = make_grid(2000.0, 3000.0, 10.0)
    I = irst.intensity_nu(g.nu, 400.0, 1.0, 0.9)
    tau = np.ones((2, g.nu.size))
    S = np.ones(g.nu.size)
    r = irst.signal_rate_e_s(g, S, I, tau, np.array([10.0, 20.0]), 0.01, 0.8)
    assert r[0] / r[1] == pytest.approx(4.0, rel=1e-12)


def test_intensity_is_emissivity_area_planck():
    nu = np.array([2500.0])
    assert irst.intensity_nu(nu, 400.0, 2.0, 0.5)[0] == pytest.approx(0.5 * 2.0 * planck_nu(nu, 400.0)[0])


def test_aperture_area_by_hand():
    assert irst.aperture_area_m2(0.2, 0.0) == pytest.approx(np.pi * 0.01)
    assert irst.aperture_area_m2(0.2, 0.5) == pytest.approx(np.pi * 0.01 * 0.75)


def test_mofn_closed_form():
    p = 0.7
    assert irst.mofn(p, 2, 3) == pytest.approx(3 * p ** 2 * (1 - p) + p ** 3, rel=1e-12)
    assert irst.mofn(p, 1, 1) == pytest.approx(p)
    assert irst.mofn(p, 3, 3) == pytest.approx(p ** 3)


def test_solved_pfa_reproduces_the_false_alarm_rate():
    for m, n in [(1, 1), (2, 3), (3, 5)]:
        pfa, k = irst.threshold_sigma(2.0, 327680, 100.0, m, n)
        assert irst.false_alarm_rate_per_hour(pfa, 327680, 100.0, m, n) == pytest.approx(2.0, rel=1e-6)
        assert k == pytest.approx(norm.isf(pfa))


def test_one_look_threshold_by_hand():
    # 1 FA/hour over 1e6 px at 10 looks/s with no confirmation: Pfa = (1/3600) / (1e6 * 10)
    pfa, _ = irst.threshold_sigma(1.0, 10 ** 6, 10.0, 1, 1)
    assert pfa == pytest.approx(1.0 / 3600.0 / 1e7, rel=1e-6)


def test_confirmation_lowers_the_threshold():
    k1 = irst.threshold_sigma(1.0, 327680, 100.0, 1, 1)[1]
    k23 = irst.threshold_sigma(1.0, 327680, 100.0, 2, 3)[1]
    assert k23 < k1


def test_pd_at_threshold_is_half():
    assert irst.pd_confirmed(4.0, 4.0, 1, 1) == pytest.approx(0.5)


def test_point_fraction_tends_to_one_for_a_tiny_blur():
    # Gaussian blur of 0.05 pixel rms and a fully active pixel: the point is always inside a pixel
    ifov = 1e-5
    f = irst.point_pixel_fraction(ifov, lambda nu: np.exp(-2 * (np.pi * 0.05 * ifov * nu) ** 2), active_width=1.0)
    assert f > 0.95


def test_point_fraction_scales_with_active_area_for_a_wide_blur():
    # a blur much wider than the pixel spreads the energy evenly, so the active fraction is ~ active^2 of the pixel
    ifov = 1e-5
    wide = lambda nu: np.exp(-2 * (np.pi * 20 * ifov * nu) ** 2)
    a = irst.point_pixel_fraction(ifov, wide, active_width=1.0)
    b = irst.point_pixel_fraction(ifov, wide, active_width=0.5)
    assert b / a == pytest.approx(0.25, rel=0.05)


def test_point_fraction_falls_with_blur():
    sharp = irst.point_pixel_fraction(1e-5, lambda nu: np.exp(-2 * (np.pi * 0.05e-5 * nu) ** 2))
    blur = irst.point_pixel_fraction(1e-5, lambda nu: np.exp(-2 * (np.pi * 0.5e-5 * nu) ** 2))
    assert blur < sharp


@pytest.fixture(scope="module")
def base():
    return irst.evaluate(IrstConfig.from_dict({"geometry": {"range_num": 14}}))


def _snr(**over):
    d = {"geometry": {"range_num": 14}}
    for k, v in over.items():
        d.setdefault(k, {}).update(v)
    return np.array(irst.evaluate(IrstConfig.from_dict(d))["snr"], float)


def test_snr_falls_with_range(base):
    s = np.array(base["snr"], float)
    assert np.all(np.diff(s) < 0)


def test_larger_source_area_scales_signal(base):
    r2 = irst.evaluate(IrstConfig.from_dict({"geometry": {"range_num": 14}, "source": {"area_m2": 0.2}}))
    assert np.allclose(np.array(r2["signal_e"]) / np.array(base["signal_e"]), 2.0, rtol=1e-6)


def test_frame_averaging_raises_snr_when_noise_limited():
    a = _snr(clutter={"clutter_rms_fraction": 0.0})
    b = _snr(clutter={"clutter_rms_fraction": 0.0}, detection={"frames_integrated": 4})
    # sqrt(4) at most (fixed-pattern noise does not average), and never worse
    assert np.all(b >= a - 1e-9) and np.all(b / a <= 2.0 + 1e-9)


def test_clutter_lowers_snr_and_does_not_average():
    a = _snr(clutter={"clutter_rms_fraction": 0.0})
    b = _snr(clutter={"clutter_rms_fraction": 0.05})
    assert np.all(b < a)


def test_headline_ranges_ordered(base):
    h = base["headline"]
    assert h["r90"]["value_km"] <= h["r50"]["value_km"]
    assert h["far_check_per_hour"] == pytest.approx(1.0, rel=1e-6)


def test_more_false_alarms_allowed_extends_range():
    r = irst.evaluate(IrstConfig.from_dict({"geometry": {"range_num": 24}}))
    v = [x["r50"]["value_km"] for x in r["range_vs_far"] if x["r50"]["value_km"]]
    assert v == sorted(v)


def test_ground_background_when_looking_down():
    r = irst.evaluate(IrstConfig.from_dict({"geometry": {"sensor_altitude_m": 8000, "source_altitude_m": 500,
                                                         "range_start_km": 10, "range_stop_km": 40, "range_num": 4}}))
    assert "ground" in r["headline"]["background"]


def test_schema_and_validation():
    s = irst_control_schema()
    keys = {c["key"] for c in s["controls"]}
    assert "source.temperature_k" in keys and "detector.kind" not in keys and "detector.netd_mk_f1" not in keys
    assert all(c["key"].split(".")[0] != "platform" for c in s["controls"])
    with pytest.raises(ValueError):
        IrstConfig.from_dict({"detection": {"confirm_m": 5, "confirm_n": 3}})
    with pytest.raises(ValueError):
        IrstConfig.from_dict({"source": {"emissivity": 0.0}})
    with pytest.raises(ValueError):
        IrstConfig.from_dict({"bogus": 1})


def test_imager_config_is_unaffected():
    from irsense.config import Config, control_schema
    assert not any(c["key"].startswith(("geometry.", "source.")) for c in control_schema()["controls"])
    assert Config().platform.altitude_agl_m == 3000.0
