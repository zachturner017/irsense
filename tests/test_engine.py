"""New physics and engine behaviour added in Phase 1: hand-computable limits."""
import numpy as np
import pytest

from irsense import engine
from irsense import optics as op
from irsense import scene as sc
from irsense.config import Config
from irsense.detector import Detector
from irsense.optics import Optics
from irsense.radiometry import make_grid

SMALL = {"platform": {"ranges": {"start_km": 4.0, "stop_km": 12.0, "num": 5}}}


def test_exponential_smear_mtf_limits():
    L = 20e-6
    nu = 1.0 / (2 * np.pi * L)
    assert op.mtf_exponential_smear(np.array([nu]), L)[0] == pytest.approx(1 / np.sqrt(2), rel=1e-12)
    assert op.mtf_exponential_smear(np.array([0.0]), L)[0] == 1.0
    assert np.all(op.mtf_exponential_smear(np.array([1e3, 1e5]), 0.0) == 1.0)


def test_thermal_time_constant_blurs_only_moving_thermal_detectors():
    base = Config.from_dict({**SMALL, "detector": {"kind": "thermal"}, "band": {"lambda_min_um": 8.0, "lambda_max_um": 12.0},
                             "scene": {"target": {"temperature_mode": "delta_t", "delta_t_k": 3.0}}})
    still = engine.evaluate(base)
    moving = engine.evaluate(base.with_overrides({"optics": {"los_rate_urad_s": 3000.0}}))
    slow = engine.evaluate(base.with_overrides({"optics": {"los_rate_urad_s": 3000.0}, "detector": {"thermal_time_constant_ms": 15.0}}))
    assert np.all(moving["frac"] < still["frac"]) and np.all(slow["frac"] < moving["frac"])
    # a still scene ignores the time constant; photon detectors ignore it entirely
    np.testing.assert_array_equal(engine.evaluate(base.with_overrides({"detector": {"thermal_time_constant_ms": 15.0}}))["snr"], still["snr"])
    ph = Config.from_dict({**SMALL, "optics": {"los_rate_urad_s": 3000.0}})
    np.testing.assert_array_equal(engine.evaluate(ph)["snr"],
                                  engine.evaluate(ph.with_overrides({"detector": {"thermal_time_constant_ms": 15.0}}))["snr"])


def test_format_px_sets_fov_and_fpa_size():
    cfg = Config.from_dict({**SMALL, "detector": {"format_px": [1280, 1024], "pitch_um": 12.0}, "optics": {"focal_length_m": 0.25}})
    fom = engine.evaluate(cfg).fom
    assert fom["fov_h_deg"] == pytest.approx(np.degrees(2 * np.arctan(1280 * 12e-6 / 0.5)), rel=1e-12)
    assert fom["fov_v_deg"] == pytest.approx(np.degrees(2 * np.arctan(1024 * 12e-6 / 0.5)), rel=1e-12)
    assert fom["fpa_width_mm"] == pytest.approx(15.36) and fom["fpa_height_mm"] == pytest.approx(12.288)


def test_fast_seb_solver_matches_banded_reference():
    w = sc.Weather(air_temp_c=15, air_temp_swing_k=14, rh_pct=60, wind_ms=1.5, cloud_cover=0.3)
    for m in ("grass", "concrete", "water"):
        a = sc.diurnal_surface_temperature(sc.MATERIALS[m], w, 45.0, 100, 1000.0)
        b = sc._diurnal_surface_temperature_reference(sc.MATERIALS[m], w, 45.0, 100, 1000.0)
        assert np.max(np.abs(a.T_surf - b.T_surf)) < 1e-6


def test_vectorised_noise_equals_scalar_noise():
    cfg = Config()
    g = make_grid(1960, 2950, 5)
    d = Detector(g, cfg.band, cfg.detector, cfg.optics, Optics(cfg.optics, cfg.detector.pitch_um))
    e, t = np.array([1e4, 3e5, 2e6]), np.array([1e-3, 2e-3, 5e-3])
    vec = d.noise(e, t, 4)
    for i in range(3):
        s = d.noise(float(e[i]), float(t[i]), 4)
        assert s.total == vec.total[i] and s.fpn == vec.fpn[i] and s.shot == vec.shot[i]


def test_range_at_pd():
    r = np.array([1.0, 2.0, 4.0, 8.0])
    out = engine.range_at_pd(r, np.array([1.0, 0.95, 0.85, 0.2]), 0.9)
    assert out["status"] == "within" and out["value_km"] == pytest.approx(np.exp(np.log(2) + 0.5 * np.log(2)))
    assert engine.range_at_pd(r, np.array([1, 1, 1, 0.95]), 0.9) == dict(value_km=8.0, status="beyond", level=0.9)
    assert engine.range_at_pd(r, np.array([0.5, 0.4, 0.3, 0.2]), 0.9)["status"] == "never"
    assert engine.range_at_pd(r, np.array([np.nan, 0.95, 0.85, 0.2]), 0.9)["value_km"] == pytest.approx(np.exp(np.log(2) + 0.5 * np.log(2)))


def test_cancel_stops_evaluation():
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 2
    with pytest.raises(engine.Cancelled):
        engine.evaluate(Config.from_dict(SMALL), cancel=cancel)


def test_physics_package_has_no_server_imports():
    """irsense must stay importable without the web stack (keeps an in-browser Pyodide build possible)."""
    import subprocess
    import sys
    code = ("import sys, irsense.engine, irsense.performance, irsense.config, irsense.cli, irsense.report, irsense.provenance; "
            "bad = [m for m in sys.modules if m.split('.')[0] in ('fastapi', 'starlette', 'uvicorn', 'irsense_server')]; "
            "assert not bad, bad")
    subprocess.run([sys.executable, "-c", code], check=True)


# ----------------------------------------------------------------------------- single-range detail
def test_detail_matches_evaluate_at_a_grid_range():
    """The detail budget is the same calculation as the range sweep: SNR and t_int agree to rounding."""
    cfg = Config.from_dict(SMALL)
    res = engine.evaluate(cfg)
    R = float(res.range_km[2])
    d = engine.detail(cfg, R, seed=3)
    assert d["valid"]
    b = d["budget"]
    assert b["snr"] == pytest.approx(res["snr"][2], rel=1e-9)
    assert b["t_int_ms"] == pytest.approx(res["t_int_ms"][2], rel=1e-12)
    # electron bookkeeping: the parts add up, the waterfall closes, noise is root-sum-square
    c = b["charge"]
    assert c["total"] == pytest.approx(c["scene_background"] + c["path_radiance"] + c["optics_emission"] + c["dark"])
    k = b["contrast"]
    assert k["no_atmosphere"] - k["atmospheric_loss"] == pytest.approx(k["at_aperture"])
    n = b["noise"]
    rss = np.sqrt(sum(n[x] ** 2 for x in ("shot", "dark_shot", "read", "quantisation", "fpn")))
    assert n["total"] == pytest.approx(rss, rel=1e-9)
    # the MTF system curve is 1 at zero frequency; ensquared energy rises to (nearly) 1
    assert d["mtf"]["system"][0] == pytest.approx(1.0, abs=1e-9)
    e = d["ensquared"]["fraction"]
    assert np.all(np.diff(e) >= -1e-12) and 0.9 < e[-1] <= 1.0 + 1e-9
    # spectra: apparent radiance = tau * L + path, per wavelength
    s = d["spectra"]
    assert np.all(np.diff(s["lambda_um"]) > 0)
    tau = np.asarray(s["transmittance"])
    assert np.allclose(s["apparent_target_W_m2_sr_um"], tau * s["target_W_m2_sr_um"] + s["path_W_m2_sr_um"], rtol=1e-12)
    img = d["image"]
    assert img["pixels"].shape == img["mean"].shape and img["seed"] == 3


def test_detail_image_seed_is_reproducible():
    cfg = Config.from_dict(SMALL)
    a = engine.detail(cfg, 8.0, seed=5)["image"]["pixels"]
    b = engine.detail(cfg, 8.0, seed=5)["image"]["pixels"]
    c = engine.detail(cfg, 8.0, seed=6)["image"]["pixels"]
    assert np.array_equal(a, b) and not np.array_equal(a, c)


def test_detail_below_sensor_altitude_is_invalid():
    cfg = Config.from_dict(SMALL)          # 3 km altitude
    assert engine.detail(cfg, 2.0)["valid"] is False


def test_per_um_conversion_conserves_band_integral():
    """Radiance per cm^-1 -> per um: the band integral is unchanged (|d nu| = 1e4 / lambda^2 |d lambda|)."""
    lam = np.linspace(3.0, 5.0, 20001)
    L_nu = np.exp(-((lam - 4.0) / 0.3) ** 2)          # arbitrary smooth spectrum, per cm^-1
    nu = 1e4 / lam
    int_nu = np.trapezoid(L_nu[::-1], nu[::-1])
    int_lam = np.trapezoid(engine._per_um(L_nu, lam), lam)
    assert int_lam == pytest.approx(int_nu, rel=1e-6)


def test_diurnal_crossovers_and_cache():
    cfg = Config.from_dict(SMALL)
    d = engine.diurnal(cfg)
    assert d["hours"][0] == 0.0 and d["hours"][-1] == 24.0
    for h in d["crossover_hours"]:                      # dT changes sign at each reported crossover
        i = np.searchsorted(d["hours"], h)
        assert d["dT_K"][i - 1] * d["dT_K"][i] <= 0
    # the hour is only echoed: changing it reuses the cached curves
    d2 = engine.diurnal(cfg.with_overrides({"site": {"local_hour": 6.0}}))
    assert d2["hour"] == 6.0 and d2["T_bg_K"] is d["T_bg_K"]
    # delta_t mode: constant contrast, no crossover
    d3 = engine.diurnal(cfg.with_overrides({"scene": {"target": {"temperature_mode": "delta_t", "delta_t_k": 4.0}}}))
    assert np.allclose(d3["dT_K"], 4.0) and d3["crossover_hours"] == []
