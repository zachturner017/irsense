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
    r = irst.signal_rate_e_s(g, S, I[None, :] * tau, np.array([10.0, 20.0]), 0.01, 0.8)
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
        assert k == pytest.approx(norm.isf(pfa / 2.0))         # both signs tested, half of the false alarms each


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


def test_pd_counts_a_darker_source_like_a_brighter_one():
    assert irst.pd_confirmed(-6.0, 4.0, 2, 3) == irst.pd_confirmed(6.0, 4.0, 2, 3)


def test_excess_is_the_contrast_through_the_path():
    """A (L_target - L_background) tau for a surface right behind the source, and no signal when the two are the same."""
    tau = np.array([[0.5, 0.2], [0.1, 0.9]])
    L_t, L_b, A = np.array([3.0, 5.0]), np.array([2.0, 7.0]), 4.0
    hid = np.full(2, A)
    np.testing.assert_allclose(irst.excess_nu(A * L_t, tau, hid, np.stack([L_b, L_b])), A * (L_t - L_b) * tau, rtol=1e-12)
    assert np.all(irst.excess_nu(A * L_t, tau, hid, np.stack([L_t, L_t])) == 0.0)


def test_radiance_beyond_leaves_the_air_in_front_alone():
    """Apparent background = L_path + tau L_b, so L_b arrives from beyond the source; an opaque path shows the air's own glow."""
    from types import SimpleNamespace as NS
    nu = np.array([1000.0, 1100.0, 1200.0])
    L_path, tau, L_b = np.array([1.0, 2.0, 3.0]), np.array([0.6, 0.3, 1e-12]), np.array([4.0, 5.0, 6.0])
    got = irst.radiance_beyond((L_path + tau * L_b)[None, :], [NS(L_path=L_path, tau=tau)], nu, 300.0)
    np.testing.assert_allclose(got[0], [4.0, 5.0, planck_nu(nu, 300.0)[2]], rtol=1e-12)


def _over_ground(**source):
    return IrstConfig.from_dict({"geometry": {"sensor_altitude_m": 3000.0, "source_altitude_m": 0.0, "range_start_km": 4.0, "range_stop_km": 30.0,
                                              "range_num": 6}, "site": {"local_hour": 3.0}, "source": source})


def test_a_source_like_the_ground_vanishes_and_a_colder_one_is_darker():
    """On the ground at the ground's own temperature and emissivity there is no contrast; colder is a negative signal, still detected."""
    from irsense import engine
    from irsense import scene as sc
    icfg = _over_ground()
    cfg = irst.to_imager_config(icfg)
    atmos, _ = engine.atmos_stage(cfg)
    thermal, _ = engine.thermal_stage(cfg)
    T_bg, _ = thermal.temperatures(cfg, atmos.hour)
    g = atmos.grid
    paths, _ = engine.path_stage(cfg, atmos, [5.0])
    Lb = sc.surface_leaving_radiance(g, thermal.bg, T_bg, atmos.illumination(paths[0].depression_deg), paths[0].depression_deg)
    La_b, _base, _s = engine.background_apparent(paths, Lb[None, :])
    beyond = irst.radiance_beyond(La_b, paths, g.nu, atmos.T_air)
    same = irst.excess_nu(2.0 * Lb, paths[0].tau[None, :], np.full(g.nu.size, 2.0), beyond)
    assert np.max(np.abs(same)) < 1e-6 * np.max(2.0 * Lb)          # opaque wavenumbers: the air's glow stands in
    hot = irst.evaluate(_over_ground(temperature_k=float(T_bg) + 60.0))
    cold = irst.evaluate(_over_ground(temperature_k=float(T_bg) - 60.0))
    assert all(v > 0 for v in hot["signal_e"]) and all(v < 0 for v in cold["signal_e"])
    assert cold["snr"][0] < -cold["headline"]["threshold_sigma"] and cold["pd"][0] > 0.9


def test_a_grey_source_reflects_the_sky_it_does_not_emit():
    """In an enclosure at one temperature a grey body looks like a black one: emitted plus reflected is A B(T)."""
    from types import SimpleNamespace as NS
    nu = np.linspace(900.0, 1100.0, 5)
    ill = NS(E_sky=np.pi * planck_nu(nu, 300.0), E_sun_horiz=np.zeros(nu.size))
    total = irst.intensity_nu(nu, 300.0, 2.0, 0.3) + irst.reflected_intensity_nu(2.0, 0.3, ill)
    np.testing.assert_allclose(total, 2.0 * planck_nu(nu, 300.0), rtol=1e-12)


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


# ---------------------------------------------------------------- slice B: scan, fluctuation, backgrounds
from irsense.config import Config  # noqa: E402


def test_fluctuation_sigma_zero_is_the_steady_source():
    snr = np.array([2.0, 5.0, 9.0])
    assert np.allclose(irst.pd_fluctuating(snr, 4.0, 2, 3, 0.0), irst.pd_confirmed(snr, 4.0, 2, 3))


def test_fluctuation_quadrature_matches_monte_carlo_and_has_unit_mean():
    rng = np.random.default_rng(3)
    s = 0.6
    x = np.exp(-0.5 * s ** 2 + s * rng.standard_normal(400_000))
    assert x.mean() == pytest.approx(1.0, abs=0.01)
    for snr, k, m, n in [(6.0, 4.0, 1, 1), (5.0, 4.5, 2, 3)]:
        mc = irst.pd_confirmed(snr * x, k, m, n).mean()
        assert irst.pd_fluctuating(snr, k, m, n, s) == pytest.approx(mc, abs=0.004)


def test_fluctuation_lowers_pd_when_the_steady_pd_is_high():
    assert irst.pd_fluctuating(9.0, 4.0, 1, 1, 0.8) < irst.pd_confirmed(9.0, 4.0, 1, 1)
    assert irst.pd_fluctuating(2.0, 4.0, 1, 1, 0.8) > irst.pd_confirmed(2.0, 4.0, 1, 1)


def test_cumulative_pd_by_hand():
    assert irst.cumulative_pd(0.5, 3) == pytest.approx(0.875)
    assert irst.cumulative_pd(0.0, 10) == 0.0 and irst.cumulative_pd(1.0, 4) == 1.0


def _timing(**over):
    d = {"detector": {"format_px": [640, 512]}}
    for k, v in over.items():
        d.setdefault(k, {}).update(v)
    c = IrstConfig.from_dict(d)
    ifov = 15e-6 / 0.30
    fov = (640 * ifov * 180 / np.pi, 512 * ifov * 180 / np.pi)
    return irst.scan_timing(c, fov, ifov), fov


def test_staring_window_time_by_hand():
    t, _ = _timing(detection={"frame_rate_hz": 50, "frames_integrated": 2, "confirm_n": 3})
    assert t["revisit_s"] == pytest.approx(3 * 2 / 50)


def test_step_stare_tiles_and_revisit_by_hand():
    t, fov = _timing(scan={"mode": "step_stare", "for_az_deg": 30.0, "for_el_deg": 10.0, "overlap_fraction": 0.0, "step_settle_s": 0.1},
                     detection={"frame_rate_hz": 100, "frames_integrated": 1, "confirm_n": 3})
    n_az = int(np.ceil((30.0 - fov[0]) / fov[0])) + 1
    n_el = int(np.ceil((10.0 - fov[1]) / fov[1])) + 1
    assert (t["n_az"], t["n_el"]) == (n_az, n_el)
    assert t["revisit_s"] == pytest.approx(n_az * n_el * (0.03 + 0.1))


def test_panoramic_dwell_looks_smear_by_hand():
    t, fov = _timing(scan={"mode": "panoramic", "for_az_deg": 360.0, "for_el_deg": 5.0, "scan_rate_deg_s": 60.0, "overlap_fraction": 0.0,
                           "smear_limit_px": 0.5},
                     detection={"frame_rate_hz": 100, "frames_integrated": 1, "confirm_n": 3})
    ifov = 15e-6 / 0.30
    assert t["dwell_s"] == pytest.approx(fov[0] / 60.0)
    assert t["looks_available"] == int(np.floor(fov[0] / 60.0 * 100))
    assert t["t_smear_s"] == pytest.approx(0.5 * ifov / np.radians(60.0))
    n_el = int(np.ceil((5.0 - fov[1]) / fov[1])) + 1
    assert t["revisit_s"] == pytest.approx(n_el * 360.0 / 60.0)


def test_too_short_a_dwell_gives_zero_pd():
    r = irst.evaluate(IrstConfig.from_dict({"geometry": {"range_num": 6},
                                            "scan": {"mode": "panoramic", "scan_rate_deg_s": 600.0},
                                            "detection": {"confirm_m": 3, "confirm_n": 3, "frame_rate_hz": 100}}))
    assert r["scan"]["looks_available"] < 3
    assert np.nansum(np.array([v or 0 for v in r["pd"]])) == 0.0
    assert any(n["label"] == "dwell too short" for n in r["notices"])


def test_panoramic_smear_caps_integration_time():
    r = irst.evaluate(IrstConfig.from_dict({"geometry": {"range_num": 6}, "scan": {"mode": "panoramic"}}))
    cap_ms = r["scan"]["t_smear_s"] * 1e3
    assert max(v for v in r["t_int_ms"] if v is not None) <= cap_ms * (1 + 1e-9)


def test_sun_separation_geometry():
    assert irst.sun_separation_deg(0.0, 0.0, 0.0, 0.0, 10.0, 10.0) == pytest.approx(0.0, abs=1e-6)
    assert irst.sun_separation_deg(90.0, 0.0, 0.0, 0.0, 10.0, 10.0) == pytest.approx(85.0, abs=0.3)
    assert irst.sun_separation_deg(0.0, 60.0, 0.0, 0.0, 10.0, 10.0) == pytest.approx(55.0, abs=0.3)


def test_sun_exclusion_warning_when_the_sun_is_in_the_field_of_regard():
    base = {"geometry": {"range_num": 4}, "site": {"local_hour": 12.0}}
    r = irst.evaluate(IrstConfig.from_dict({**base, "scan": {"mode": "step_stare", "for_az_deg": 360.0, "for_el_deg": 90.0, "el_center_deg": 45.0}}))
    assert r["sun"]["warn"]
    r2 = irst.evaluate(IrstConfig.from_dict({**base, "site": {"local_hour": 0.0}}))
    assert not r2["sun"]["warn"]


def test_fresnel_normal_incidence_by_hand():
    assert irst.fresnel_unpolarised(1.0, 1.33) == pytest.approx(((1.33 - 1) / (1.33 + 1)) ** 2)


def test_glint_mirror_geometry_closed_form():
    # sun at 60 deg elevation, sensor on the opposite side at 60 deg: a flat facet reflects it (beta = 0, omega = 30 deg)
    W = 5.0
    sig2 = 0.003 + 0.00512 * W
    expect = irst.fresnel_unpolarised(np.cos(np.radians(30))) / (np.pi * sig2) / (4 * np.sin(np.radians(60)))
    assert irst.cox_munk_glint_factor(60, 0, 60, 180, W) == pytest.approx(expect, rel=1e-9)
    assert irst.cox_munk_glint_factor(60, 0, 60, 0, W) < 1e-3 * expect          # looking toward the sun: the facet tilt is huge, so almost no glint
    assert irst.cox_munk_glint_factor(-5, 0, 60, 180, W) == 0.0                 # sun below the horizon


def test_glint_widens_with_wind():
    calm = irst.cox_munk_glint_factor(60, 0, 40, 180, 1.0)
    windy = irst.cox_munk_glint_factor(60, 0, 40, 180, 12.0)
    off = irst.cox_munk_glint_factor(60, 0, 20, 180, 1.0)
    assert off < calm           # a calm sea only glints near the mirror direction
    assert windy > 0


def test_clear_cloud_equals_sky_and_thick_cloud_changes_the_background():
    geo = {"source_altitude_m": 6000.0, "sensor_altitude_m": 2000.0, "range_start_km": 20, "range_stop_km": 60, "range_num": 4}
    sky = irst.evaluate(IrstConfig.from_dict({"geometry": geo}))
    clear = irst.evaluate(IrstConfig.from_dict({"geometry": geo, "background": {"kind": "cloud", "cloud_optical_depth": 0.0, "cloud_height_m": 9000}}))
    assert "cloud" in clear["headline"]["background"]
    assert np.allclose(np.array(sky["bg_e"], float), np.array(clear["bg_e"], float), rtol=1e-3)   # equal up to the two path discretisations
    thick = irst.evaluate(IrstConfig.from_dict({"geometry": geo, "background": {"kind": "cloud", "cloud_optical_depth": 20.0, "cloud_height_m": 9000,
                                                                              "cloud_edge_density": 0.3}}))
    assert not np.allclose(np.array(sky["bg_e"], float), np.array(thick["bg_e"], float))
    assert np.nanmax(np.array(thick["sigma_edge"], float)) > 0           # edge clutter exists only with a cloud


def test_edge_clutter_is_zero_at_density_zero_and_one():
    geo = {"source_altitude_m": 6000.0, "sensor_altitude_m": 2000.0, "range_start_km": 20, "range_stop_km": 60, "range_num": 4}
    for p in (0.0, 1.0):
        r = irst.evaluate(IrstConfig.from_dict({"geometry": geo, "background": {"kind": "cloud", "cloud_optical_depth": 20.0, "cloud_height_m": 9000,
                                                                                "cloud_edge_density": p}}))
        assert np.nanmax(np.array(r["sigma_edge"], float)) == 0.0


def test_sea_background_labelled_and_glint_adds_background():
    geo = {"source_altitude_m": 300.0, "sensor_altitude_m": 3000.0, "range_start_km": 5, "range_stop_km": 30, "range_num": 4}
    site = {"local_hour": 12.0}
    a = irst.evaluate(IrstConfig.from_dict({"geometry": geo, "site": site, "background": {"kind": "sea", "sea_glint": False}}))
    b = irst.evaluate(IrstConfig.from_dict({"geometry": geo, "site": site, "background": {"kind": "sea", "sea_glint": True, "sea_wind_ms": 8.0}}))
    assert a["headline"]["background"] == ["sea"]
    assert np.all(np.array(b["bg_e"], float) >= np.array(a["bg_e"], float))


def test_band_shootout_covers_every_band():
    out = irst.band_shootout(IrstConfig.from_dict({"geometry": {"range_num": 8}}))
    assert [o["band"] for o in out] == ["SWIR", "eSWIR", "MWIR", "LWIR"]
    assert all("r90" in o or "error" in o for o in out)


# ---------------------------------------------------------------- synthetic image
from irsense.clutter import filtered_fraction  # noqa: E402


def test_clutter_field_variance_matches_the_models_filtered_fraction():
    ifov, th, p = 5e-5, 2e-3, 3.0
    mtf = lambda f: np.exp(-2 * (np.pi * 0.4 * ifov * f) ** 2) * np.abs(np.sinc(f * ifov))
    ws = 0.5 * 9 * ifov
    rng = np.random.default_rng(1)
    sd = np.mean([irst.local_mean_subtract(irst.clutter_field(256, ifov, th, p, mtf, rng), ifov, ws).std() for _ in range(16)])
    assert sd == pytest.approx(filtered_fraction(th, p, mtf, ifov, ws), rel=0.05)


def test_unfiltered_clutter_field_variance_below_the_fine_scale_sigma():
    ifov, th, p = 5e-5, 2e-3, 3.0
    x = irst.clutter_field(256, ifov, th, p, lambda f: np.ones_like(f), np.random.default_rng(2), apply_mtf=False)
    from irsense.clutter import variance_fraction_below
    assert x.var() == pytest.approx(variance_fraction_below(0.5 / ifov, th, p), rel=0.15)   # only frequencies up to Nyquist exist


@pytest.fixture(scope="module")
def noise_only():
    return IrstConfig.from_dict({"clutter": {"clutter_rms_fraction": 0.0}})


def test_image_statistic_is_unit_variance_without_a_source(noise_only):
    sd = [np.array(irst.render_sky_image(noise_only, 115.0, seed=s, with_source=False)["z"]).std() for s in range(1, 9)]
    assert np.mean(sd) == pytest.approx(1.0, abs=0.03)


def test_source_peak_matches_the_model_snr_on_average(noise_only):
    ims = [irst.render_sky_image(noise_only, 115.0, seed=s) for s in range(1, 25)]
    snr = ims[0]["model_snr"]
    assert np.mean([i["peak_z"] for i in ims]) == pytest.approx(snr, rel=0.12)       # peak of a 3x3 patch: a little high


def test_image_is_reproducible_and_seeds_differ(noise_only):
    a, b, c = (irst.render_sky_image(noise_only, 115.0, seed=s) for s in (4, 4, 5))
    assert a["z"] == b["z"] and a["z"] != c["z"]


def test_fluctuation_factor_has_unit_mean_in_images():
    cfg = IrstConfig.from_dict({"source": {"fluctuation": "lognormal", "fluct_sigma": 0.5}, "clutter": {"clutter_rms_fraction": 0.0}})
    f = [irst.render_sky_image(cfg, 115.0, seed=s, size=16)["fluctuation_factor"] for s in range(1, 41)]
    assert np.mean(f) == pytest.approx(1.0, abs=0.15) and np.std(f) > 0.2


def test_cloud_image_has_cloud_pixels_and_assumption_notices():
    geo = {"source_altitude_m": 6000.0, "sensor_altitude_m": 2000.0}
    cfg = IrstConfig.from_dict({"geometry": geo, "background": {"kind": "cloud", "cloud_optical_depth": 20.0, "cloud_height_m": 9000, "cloud_edge_density": 0.3}})
    im = irst.render_sky_image(cfg, 40.0, seed=2)
    assert 0.2 < im["cloud_fraction"] < 0.4
    assert any(n["module"].startswith("irst.py (cloud") for n in im["notices"])
    assert any(n["label"] == "synthetic image" for n in im["notices"])


def test_image_rejects_bad_size_and_invalid_range(noise_only):
    with pytest.raises(ValueError):
        irst.render_sky_image(noise_only, 115.0, size=15)
    with pytest.raises(ValueError):
        irst.render_sky_image(IrstConfig.from_dict({"geometry": {"sensor_altitude_m": 8000, "source_altitude_m": 0}}), 5.0)


def test_image_endpoint_validates_and_returns():
    from fastapi.testclient import TestClient
    from irsense_server.app import create_app
    c = TestClient(create_app())
    ok = c.post("/api/irst/image", json={"config": {}, "range_km": 100, "seed": 2, "size": 32})
    assert ok.status_code == 200 and len(ok.json()["z"]) == 32 and len(ok.json()["frame_e"][0]) == 32
    for bad in ({"range_km": -1}, {"range_km": 100, "size": 33}, {"range_km": 100, "seed": -1}, {"range_km": 100, "seed": True}):
        assert c.post("/api/irst/image", json={"config": {}, **bad}).status_code == 422
    assert c.post("/api/irst/image", json={"config": {"bogus": 1}, "range_km": 100}).status_code == 422


def test_all_irst_presets_load_and_have_a_finite_detection_range():
    from irsense_server.app import load_irst_presets
    ps = {p["id"]: p for p in load_irst_presets()}
    assert {"irst_sky_mwir", "irst_sky_lwir", "irst_sky_swir"} <= set(ps)
    for pid in ("irst_sky_lwir", "irst_sky_swir"):
        cfg = IrstConfig.from_dict(ps[pid]["config"])
        h = irst.evaluate(cfg)["headline"]
        assert h["r50"]["value_km"] is not None and 5 < h["r50"]["value_km"] < 200, pid
        assert ps[pid]["illustrative"] and "illustrative" in ps[pid]["name"]
    assert ps["irst_sky_lwir"]["config"]["band"]["name"] == "LWIR" and ps["irst_sky_swir"]["config"]["band"]["name"] == "SWIR"


# ---- well fill on the IRST page (Wyrmsight Chapter 4, C4-1)
def test_well_fill_is_the_collected_charge_over_the_full_well(base):
    wf, wb = np.array(base["well_fill"], float), np.array(base["well_fill_bg"], float)
    assert np.all(np.isfinite(wf)) and np.all(wf > wb) and np.all(wb > 0)
    # the source pixel holds the background pixel's charge plus the source's share of the signal
    fw = IrstConfig().detector.full_well_e
    assert np.allclose((wf - wb) * fw, np.array(base["signal_e"], float), rtol=1e-9)


def test_well_fill_scales_with_a_fixed_integration_time_and_the_full_well():
    def run(t, fw=1.0e7):
        return irst.evaluate(IrstConfig.from_dict({"geometry": {"range_num": 6}, "clutter": {"clutter_rms_fraction": 0.0},
                                                   "detector": {"integration_time_ms": t, "full_well_e": fw}}))
    a, b, c = run(1.0), run(2.0), run(2.0, fw=2.0e7)
    assert np.allclose(np.array(b["well_fill"]) / np.array(a["well_fill"]), 2.0, rtol=1e-9)
    assert np.allclose(np.array(b["well_fill_bg"]) / np.array(c["well_fill_bg"]), 2.0, rtol=1e-9)


def test_auto_integration_fills_the_background_pixel_to_its_target():
    r = irst.evaluate(IrstConfig.from_dict({"geometry": {"range_num": 6}, "detector": {"integration_time_ms": "auto", "max_integration_ms": 1000.0},
                                            "detection": {"frame_rate_hz": 0.5}}))
    assert np.allclose(np.array(r["well_fill_bg"], float), IrstConfig().detector.auto_fill_fraction, rtol=1e-6)


def test_an_overflowing_well_is_flagged_amber():
    r = irst.evaluate(IrstConfig.from_dict({"geometry": {"range_num": 6}, "detector": {"integration_time_ms": 10.0, "full_well_e": 1.0e5}}))
    assert np.nanmax(np.array(r["well_fill_bg"], float)) > 1.0
    n = [n for n in r["notices"] if n["label"] == "pixel saturates"]
    assert len(n) == 1 and n[0]["level"] == "amber" and "detector.integration_time_ms" in n[0]["keys"]


# ---- the uncooled (thermal) crystal on the IRST page (Wyrmsight Chapter 4, E4)
_LW_THERMAL = {"band": {"name": "LWIR", "lambda_min_um": 8.0, "lambda_max_um": 12.0, "edge_width_um": 0.1},
               "detector": {"kind": "thermal", "netd_mk_f1": 50.0}, "geometry": {"range_num": 8},
               "clutter": {"clutter_rms_fraction": 0.0}}


def _thermal(**over):
    d = {k: dict(v) for k, v in _LW_THERMAL.items()}
    for k, v in over.items():
        d.setdefault(k, {}).update(v)
    return irst.evaluate(IrstConfig.from_dict(d))


def test_thermal_crystal_needs_a_long_wave_band():
    with pytest.raises(ValueError, match="long-wave"):
        IrstConfig.from_dict({"detector": {"kind": "thermal"}})          # the default band is the Middle Glow
    IrstConfig.from_dict(_LW_THERMAL)


def test_thermal_noise_is_the_netd_and_has_no_well():
    a, b = _thermal(), _thermal(detector={"netd_mk_f1": 25.0})
    assert np.allclose(np.array(b["snr"]) / np.array(a["snr"]), 2.0, rtol=1e-9)     # noise-limited: SNR goes as 1/NETD
    assert np.all(np.isnan(np.array(a["well_fill"], float))) and np.all(np.isnan(np.array(a["t_int_ms"], float)))
    assert any(n["label"] == "uncooled detector" for n in a["notices"])
    c = _thermal(detection={"frames_integrated": 4})
    assert np.allclose(np.array(c["snr"]) / np.array(a["snr"]), 2.0, rtol=1e-9)     # no fixed pattern: frames average as √N


def test_thermal_signal_is_the_point_power_spread_over_a_pixel():
    """dL = F P / (A_pix Ω): the aperture power of the source, the share F in the brightest pixel, as an extended radiance."""
    from irsense import engine
    from irsense.detector import Detector
    from irsense.optics import Optics
    icfg = IrstConfig.from_dict(_LW_THERMAL)
    r = irst.evaluate(icfg)
    cfg = irst.to_imager_config(icfg)
    atmos, _ = engine.atmos_stage(cfg)
    R = np.array(r["ranges_km"], float)
    paths, _ = engine.path_stage(cfg, atmos, R)
    g = atmos.grid
    opt = Optics(cfg.optics, cfg.detector.pitch_um)
    det = Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    s = icfg.source
    I = irst.source_intensity_nu(g.nu, s) + irst.reflected_intensity_nu(s.area_m2, s.emissivity, atmos.illumination(0.0))
    A_ap = irst.aperture_area_m2(cfg.optics.aperture_diameter_m, cfg.optics.obscuration_ratio)
    tau = np.stack([p.tau for p in paths])
    hidden = np.stack([p.bg_L_path - p.L_path for p in paths])       # the sky beyond the source
    P = A_ap * g.integrate((I[None, :] * tau - s.area_m2 * hidden) * det.S[None, :]) / (R * 1e3)[:, None].ravel() ** 2
    expect = np.array(r["frac"]) * P / (det.A_pix * opt.omega_eff)
    assert np.allclose(np.array(r["signal_e"]), expect, rtol=1e-9)
    fom = det.figures_of_merit()
    assert np.allclose(np.array(r["sigma_noise"]), fom["NETD_mK"] * 1e-3 * fom["dL_dT"], rtol=1e-12)


def test_cooled_crystal_reaches_further_than_uncooled_and_the_look_is_refused():
    cooled = _thermal(detector={"kind": "photon", "qe_cut_off_um": 12.4, "qe_edge_um": 0.3, "dark_current_e_s": 3.0e7,
                                "read_noise_e": 300.0, "full_well_e": 2.0e7, "integration_time_ms": "auto"})
    assert np.all(np.array(cooled["snr"]) > np.array(_thermal()["snr"]))
    with pytest.raises(ValueError, match="uncooled"):
        irst.render_sky_image(IrstConfig.from_dict(_LW_THERMAL), 20.0)
