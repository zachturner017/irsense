"""Physics regression tests: analytic limits, conservation/consistency, and LOWTRAN7 agreement."""
from pathlib import Path

import numpy as np
import pytest
from scipy.stats import norm

from irsense import atmosphere as atm
from irsense import optics as op
from irsense import propagation as pp
from irsense import scene as sc
from irsense.config import Config
from irsense.performance import Scenario, detection_threshold
from irsense.radiometry import SIGMA, SpectralGrid, make_grid, planck_nu, solar_exo_irradiance_nu
from irsense.validation import run_validation


# ------------------------------------------------------------------ radiometry
def test_planck_integrates_to_stefan_boltzmann():
    g = SpectralGrid(np.arange(2.0, 60000.0, 2.0))
    for T in (250.0, 300.0, 500.0):
        assert g.integrate(planck_nu(g.nu, T)) == pytest.approx(SIGMA * T**4 / np.pi, rel=3e-3)


def test_wien_peak_in_wavenumber():
    """Wavenumber-domain Wien law: nu_max = 1.9610 * T  cm^-1 (T in K)."""
    g = SpectralGrid(np.arange(10.0, 20000.0, 1.0))
    for T in (250.0, 300.0, 600.0):
        assert g.nu[np.argmax(planck_nu(g.nu, T))] == pytest.approx(1.9610 * T, rel=0.005)


def test_solar_constant():
    g = SpectralGrid(np.arange(50.0, 60000.0, 5.0))
    assert g.integrate(solar_exo_irradiance_nu(g.nu)) == pytest.approx(1361.0, rel=0.01)


# ------------------------------------------------------------------ atmosphere
def test_geometry_round_trip_and_flat_limit():
    h = 3.0
    for R in (4.0, 10.0, 30.0):
        dep = float(atm.depression_for_range(h, 0.0, R))
        assert atm.range_to_height(h, dep, 0.0) == pytest.approx(R, rel=1e-6)
    assert float(atm.depression_for_range(3.0, 0.0, 5.0)) == pytest.approx(np.degrees(np.arcsin(3 / 5)), abs=0.35)


def test_profile_overrides_and_hydrostatics():
    p = atm.Profile.from_afgl("midlatitude_summer", T0_k=303.15, rh0=0.8, p0_hpa=1000.0)
    s = p.surface
    assert s["T_k"] == pytest.approx(303.15) and s["rh"] == pytest.approx(0.8, rel=1e-3) and s["p_hpa"] == pytest.approx(1000.0)
    assert np.all(np.diff(p.p_hpa) < 0)
    assert np.all(p.rho_w <= atm.sat_vapor_density(p.T_k) + 1e-9)


def test_band_model_matches_held_out_lowtran7():
    v = run_validation()
    assert v["n_cases"] > 150
    assert v["bands"]["MWIR 3-5 um"]["rms"] < 0.02
    assert v["bands"]["LWIR 8-12 um"]["rms"] < 0.03
    assert v["rms_per_bin"] < 0.03


def test_transmittance_monotone_in_range_humidity_and_visibility():
    g = make_grid(2000, 2800, 5)
    prof = atm.Profile.from_afgl("midlatitude_summer")
    hy = pp.Hydrometeors()
    geom = atm.make_path(1.0, 0.0, 20.0, constant_altitude=True)
    ps = pp.integrate_path(prof, hy, geom, g)
    band = ps.tau_total.mean(axis=1)
    assert np.all(np.diff(band) <= 1e-9) and band[0] == pytest.approx(1.0) and band[-1] > 0
    hazy = pp.integrate_path(prof, pp.Hydrometeors(visibility_km=3.0), geom, g).tau_total[-1].mean()
    assert hazy < ps.tau_total[-1].mean()
    wet = atm.Profile.from_afgl("midlatitude_summer", rh0=0.95)
    dry = atm.Profile.from_afgl("midlatitude_summer", rh0=0.10)
    assert pp.integrate_path(wet, hy, geom, g).tau_total[-1].mean() < pp.integrate_path(dry, hy, geom, g).tau_total[-1].mean()


def test_opaque_band_path_radiance_approaches_planck_of_air():
    """Kirchhoff: in the saturated 4.3 um CO2 band a long path emits like a blackbody at air temperature."""
    g = SpectralGrid(np.arange(2300.0, 2400.0, 5.0))
    prof = atm.Profile.from_afgl("us_standard_1976")
    geom = atm.make_path(0.0, 0.0, 30.0, constant_altitude=True)
    ps = pp.integrate_path(prof, pp.Hydrometeors(), geom, g)
    assert ps.tau_total[-1].max() < 1e-3
    ratio = ps.L_path[-1] / planck_nu(g.nu, prof.surface["T_k"])
    assert 0.9 < ratio.mean() < 1.02


def test_rain_extinction_matches_marshall_palmer_power_law():
    for R in (1.0, 5.0, 25.0):
        assert pp.marshall_palmer_ext(R) == pytest.approx(0.365 * R**0.63, rel=0.05)


def test_fried_parameter_scalings():
    geom = atm.make_path(0.5, 0.0, 5.0, constant_altitude=True)
    r_a, r_b = pp.fried_parameter(geom, 4.0, 1e-14), pp.fried_parameter(geom, 8.0, 1e-14)
    assert r_b / r_a == pytest.approx(2.0 ** 1.2, rel=1e-6)
    assert pp.fried_parameter(geom, 4.0, 1e-13) < r_a


# ------------------------------------------------------------------ optics
def test_mtf_limits():
    nu_c = 0.1 / 4e-6
    assert op.mtf_diffraction(np.array([0.0]), 4.0, 0.1)[0] == pytest.approx(1.0)
    assert op.mtf_diffraction(np.array([nu_c * 1.2]), 4.0, 0.1)[0] == pytest.approx(0.0, abs=1e-12)
    s = 0.3
    exact = (2 / np.pi) * (np.arccos(s) - s * np.sqrt(1 - s * s))
    assert op.mtf_diffraction(np.array([s * nu_c]), 4.0, 0.1)[0] == pytest.approx(exact, abs=1e-12)
    xs, prof = op._annular_otf_table(0.02)
    assert np.interp(s, xs, prof) == pytest.approx(exact, abs=0.01)
    assert op.mtf_diffraction(np.array([0.5 * nu_c]), 4.0, 0.1, 0.4)[0] < op.mtf_diffraction(np.array([0.5 * nu_c]), 4.0, 0.1, 0.0)[0]


def test_turbulence_mtf_decreases_with_weaker_r0():
    nu = np.array([2000.0])
    assert op.mtf_turbulence(nu, 4.0, 0.05, 0.1)[0] < op.mtf_turbulence(nu, 4.0, 0.5, 0.1)[0] <= 1.0
    assert op.mtf_turbulence(nu, 4.0, np.inf, 0.1)[0] == 1.0


# ------------------------------------------------------------------ scene
def test_sun_geometry():
    assert sc.sun_position(0.0, 80, 12.0)[0] == pytest.approx(90.0, abs=2.0)
    assert sc.sun_position(40.0, 355, 12.0)[0] == pytest.approx(90 - 40 - 23.4, abs=1.0)
    assert sc.sun_position(33.0, 180, 0.0)[0] < 0


def test_diurnal_cycle_is_periodic_and_ordered():
    w = sc.Weather(air_temp_c=20, air_temp_swing_k=10, rh_pct=40, wind_ms=3)
    res = {m: sc.diurnal_surface_temperature(sc.MATERIALS[m], w, 33.0, 180, 1000.0) for m in ("grass", "asphalt", "water")}
    for d in res.values():
        assert abs(d.T_surf[0] - d.T_surf[-1]) < 0.5
        assert 10.5 < d.hours[np.argmax(d.T_surf)] < 16.5
    swing = {m: d.T_surf.max() - d.T_surf.min() for m, d in res.items()}
    assert swing["water"] < swing["grass"] < swing["asphalt"]


# ------------------------------------------------------------------ config
def test_config_rejects_bad_input():
    with pytest.raises(ValueError):
        Config.from_dict({"optics": {"aperure_diameter_m": 0.1}})
    with pytest.raises(ValueError):
        Config.from_dict({"band": {"lambda_min_um": 5.0, "lambda_max_um": 4.0}})
    with pytest.raises(ValueError):
        Config.from_dict({"atmosphere": {"rh_pct": 140}})
    assert Config.from_dict({"detector": {"full_well_e": "1.0e7"}}).detector.full_well_e == 1.0e7


# ------------------------------------------------------------------ end-to-end behaviour
@pytest.fixture(scope="module")
def base_cfg():
    return Config.from_dict({"platform": {"ranges": {"start_km": 4.0, "stop_km": 25.0, "num": 6}}})


def test_noise_budget_limits(base_cfg):
    s = Scenario(base_cfg.with_overrides({"detector": {"read_noise_e": 0.0, "dark_current_e_s": 0.0, "fpn_fraction": 0.0, "adc_bits": 24}}))
    nb = s.det.noise(1.0e6, 1e-3)
    assert nb.total == pytest.approx(np.sqrt(1.0e6 + s.det.self_emission_rate() * 1e-3), rel=1e-3)
    s2 = Scenario(base_cfg)
    a, b = s2.det.noise(1e6, 1e-3, 1), s2.det.noise(1e6, 1e-3, 4)
    assert b.total < a.total and b.fpn == a.fpn


def test_sensor_chain_trends(base_cfg):
    r = Scenario(base_cfg).evaluate()
    assert np.all(np.diff(np.abs(r["snr"])) < 0) and np.all(np.diff(r["tau_band"]) < 0)
    assert np.all((r["pd"] >= 0) & (r["pd"] <= 1)) and np.all(r["frac"] <= 1.0 + 1e-9)
    rain = Scenario(base_cfg.with_overrides({"atmosphere": {"rain_rate_mm_hr": 5.0}})).evaluate()
    assert np.all(rain["tau_band"] < r["tau_band"])


def test_detection_is_polarity_symmetric(base_cfg):
    assert detection_threshold(base_cfg) == pytest.approx(norm.isf(base_cfg.processing.pfa_per_pixel / 2))
    def pd(dt):
        c = base_cfg.with_overrides({"scene": {"target": {"temperature_mode": "delta_t", "delta_t_k": dt}}})
        return Scenario(c).evaluate([15.0])["pd"][0]
    hot, cold = pd(+0.5), pd(-0.5)
    assert cold > 0.01 and hot > 0.01 and abs(hot - cold) < 0.5      # not zeroed for the cold target


def test_thermal_detector_path_runs():
    cfg = Config.from_yaml(Path(__file__).parents[1] / "configs" / "lwir_microbolometer.yaml")
    r = Scenario(cfg.with_overrides({})).evaluate([2.0, 6.0])
    assert np.all(np.isfinite(r["snr"])) and r["snr"][0] > r["snr"][1] > 0
