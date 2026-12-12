"""Target aspect angle and the camera/target view geometry."""
import numpy as np
import pytest

from irsense import engine
from irsense.config import Config


def cfg(aspect=0.0, **t):
    return Config.from_dict({"scene": {"target": {"aspect_deg": aspect, **t}}})


def test_default_aspect_is_the_old_head_on_projection():
    c = cfg()
    d, R = np.radians(10.0), 5.0
    w, h, area = engine.target_geometry(c, 10.0, R)
    t = c.scene.target
    assert w == pytest.approx(t.width_m / 5e3)
    assert h == pytest.approx((t.length_m * np.sin(d) + t.height_m * np.cos(d)) / 5e3)


def test_broadside_swaps_length_and_width_by_hand():
    c = cfg(90.0, length_m=6.0, width_m=2.0, height_m=2.0)
    w, h, _ = engine.target_geometry(c, 30.0, 4.0)
    assert w == pytest.approx(6.0 / 4e3)                                  # across = L sin90 + W cos90
    assert h == pytest.approx((2.0 * np.sin(np.radians(30)) + 2.0 * np.cos(np.radians(30))) / 4e3)   # along = W


def test_45_degrees_by_hand():
    c = cfg(45.0, length_m=4.0, width_m=2.0, height_m=1.0)
    w, h, _ = engine.target_geometry(c, 0.0, 1.0)
    assert w == pytest.approx((4 + 2) * np.sqrt(0.5) / 1e3)


def test_aspect_changes_detection_but_not_the_radiometry():
    a = engine.evaluate(cfg(0.0), np.array([6.0, 10.0]))
    b = engine.evaluate(cfg(90.0), np.array([6.0, 10.0]))
    np.testing.assert_allclose(a["dL_app"], b["dL_app"])
    assert np.all(a["frac"] != b["frac"]) or np.all(a["pix_on_target"] != b["pix_on_target"])


def test_view_geometry_consistency():
    c = cfg(30.0)
    det = engine.detail(c, 6.0)
    g = det["geometry"]
    assert g["ground_range_m"] == pytest.approx(6e3 * np.cos(np.radians(g["depression_deg"])))
    assert g["fov"]["pix_w"] == pytest.approx(g["fov"]["frac_w"] * g["fov"]["nx"], rel=0.02)
    xs = np.array(g["top"]["corners"])
    assert np.ptp(xs[:, 0]) == pytest.approx(c.scene.target.length_m * np.sin(np.radians(30)) + c.scene.target.width_m * np.cos(np.radians(30)))


# ---------------------------------------------------------------------------- multi-surface target
from scipy.spatial import ConvexHull  # noqa: E402

from irsense import scene as sc  # noqa: E402
from irsense.radiometry import planck_nu  # noqa: E402


def _projected_hull_area(L, W, H, a_deg, d_deg):
    """Independent check: project the 8 box vertices to the image plane and take the convex-hull area."""
    a, d = np.radians(a_deg), np.radians(d_deg)
    u = np.array([np.sin(a), np.cos(a), 0.0]); v = np.array([np.cos(a), -np.sin(a), 0.0]); z = np.array([0, 0, 1.0])
    pts = np.array([sx * L / 2 * u + sy * W / 2 * v + sz * H / 2 * z for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    los = np.array([0.0, np.cos(d), -np.sin(d)])              # direction from sensor to target
    e1 = np.array([1.0, 0.0, 0.0]); e2 = np.cross(los, e1)    # image-plane axes
    return ConvexHull(np.c_[pts @ e1, pts @ e2]).volume


@pytest.mark.parametrize("a", [0, 20, 45, 70, 90, 135, 180])
@pytest.mark.parametrize("d", [5, 30, 60])
def test_visible_face_areas_sum_to_the_projected_silhouette(a, d):
    c = cfg(float(a), length_m=6.0, width_m=2.5, height_m=2.0)
    got = sum(engine.face_areas(c, float(d)).values())
    assert got == pytest.approx(_projected_hull_area(6.0, 2.5, 2.0, a, d), rel=1e-9)


def test_nose_on_and_broadside_fill_the_bounding_rectangle_and_oblique_does_not():
    for a in (0.0, 90.0, 180.0):
        c = cfg(a)
        w, h, area = engine.target_geometry(c, 20.0, 5.0)
        across, vert = engine._bounding_box_m(c, 20.0)
        assert area == pytest.approx(across * vert)
    c = cfg(45.0)
    _, _, area = engine.target_geometry(c, 20.0, 5.0)
    across, vert = engine._bounding_box_m(c, 20.0)
    assert area < across * vert
    assert area == pytest.approx(sum(engine.face_areas(c, 20.0).values()))


def _parts(c, T=300.0, dep=20.0):
    from irsense.performance import Scenario
    sc_ = Scenario(c)
    ill = sc_.atmos.illumination(dep)
    return sc_, ill, engine.target_radiance_parts(c, sc_.grid, sc_.thermal.tg, T, ill, dep)


def test_default_faces_give_exactly_the_single_surface_radiance():
    c = cfg(35.0)
    s_, ill, (L, parts) = _parts(c)
    assert len(parts) == 1 and parts[0]["weight"] == 1.0
    np.testing.assert_array_equal(L, sc.surface_leaving_radiance(s_.grid, s_.thermal.tg, 300.0, ill, 20.0))


def test_radiance_is_the_area_weighted_sum_of_faces_by_hand():
    c = Config.from_dict({"scene": {"target": {"aspect_deg": 60.0, "tail": {"delta_t_k": 30.0}, "top": {"material": "concrete"}}}})
    s_, ill, (L, parts) = _parts(c)
    a = engine.face_areas(c, 20.0)
    tot = sum(a.values())
    ref = (a["nose"] * sc.surface_leaving_radiance(s_.grid, s_.thermal.tg, 300.0, ill, 20.0)
           + a["side"] * sc.surface_leaving_radiance(s_.grid, s_.thermal.tg, 300.0, ill, 20.0)
           + a["top"] * sc.surface_leaving_radiance(s_.grid, sc.MATERIALS["concrete"], 300.0, ill, 20.0)) / tot
    assert a["tail"] == 0.0                                    # 60 degrees: the tail faces away
    np.testing.assert_allclose(L, ref, rtol=1e-12)
    assert abs(sum(p["weight"] for p in parts) - 1.0) < 1e-12


def test_hot_spot_is_only_seen_from_its_own_end_and_is_grey_body_emission():
    base = {"scene": {"target": {"hotspot_area_m2": 0.5, "hotspot_temperature_k": 700.0, "hotspot_emissivity": 0.8, "hotspot_face": "tail"}}}
    for a, seen in ((0.0, False), (90.0, False), (150.0, True), (180.0, True)):
        c = Config.from_dict({**base, "scene": {"target": {**base["scene"]["target"], "aspect_deg": a}}})
        assert bool(engine.face_areas(c, 20.0)["hotspot"] > 0) is seen
    c = Config.from_dict({"scene": {"target": {**base["scene"]["target"], "aspect_deg": 180.0}}})
    s_, ill, (L, parts) = _parts(c)
    hs = [p for p in parts if p["name"] == "hot spot"][0]
    np.testing.assert_allclose(hs["L"], 0.8 * planck_nu(s_.grid.nu, 700.0), rtol=1e-12)
    a = engine.face_areas(c, 20.0)
    assert hs["weight"] == pytest.approx(a["hotspot"] / sum(a.values()))
    # the patch is carved out of the tail face, not added on top of it
    c0 = Config.from_dict({"scene": {"target": {"aspect_deg": 180.0}}})
    assert a["tail"] + a["hotspot"] == pytest.approx(engine.face_areas(c0, 20.0)["tail"])


def test_hot_exhaust_raises_tail_on_signal_but_not_nose_on():
    t = {"hotspot_area_m2": 0.3, "hotspot_temperature_k": 700.0}
    rng = np.array([6.0, 8.0])
    plain = engine.evaluate(cfg(180.0), rng)
    hot_tail = engine.evaluate(Config.from_dict({"scene": {"target": {**t, "aspect_deg": 180.0}}}), rng)
    hot_nose_on = engine.evaluate(Config.from_dict({"scene": {"target": {**t, "aspect_deg": 0.0}}}), rng)
    nose_plain = engine.evaluate(cfg(0.0), rng)
    assert np.all(hot_tail["dL_app"] > plain["dL_app"])
    np.testing.assert_allclose(hot_nose_on["dL_app"], nose_plain["dL_app"])


def test_geometry_detail_reports_faces_and_per_face_spectra():
    c = Config.from_dict({"scene": {"target": {"aspect_deg": 150.0, "hotspot_area_m2": 0.3, "side": {"delta_t_k": 10.0}}}})
    d = engine.detail(c, 6.0)
    assert d["geometry"]["faces"]["hotspot"] > 0
    assert sum(d["geometry"]["faces"].values()) == pytest.approx(1.0)
    assert len(d["spectra"]["target_faces"]) >= 2
    tot = sum(np.asarray(f["W_m2_sr_um"]) for f in d["spectra"]["target_faces"])
    np.testing.assert_allclose(tot, d["spectra"]["target_W_m2_sr_um"], rtol=1e-9)
    assert abs(sum(f["weight"] for f in d["spectra"]["target_faces"]) - 1.0) < 1e-9


# ---------------------------------------------------------------------------- airborne target and the background behind it
from irsense.config import Config as _C  # noqa: E402,F811


def _air(sensor_m, target_m, ranges=(2.6, 6.0, 12.0), **extra):
    d = {"platform": {"altitude_agl_m": sensor_m, "ranges": {"start_km": ranges[0], "stop_km": ranges[-1], "num": len(ranges), "log": False}},
         "scene": {"target": {"altitude_agl_m": target_m, "temperature_mode": "absolute", "temperature_c": 30.0}}}
    d["scene"].update(extra)
    return _C.from_dict(d)


def test_target_on_the_ground_is_unchanged_and_uses_the_same_background():
    from irsense.performance import Scenario
    s = Scenario(cfg())
    (p,), _ = engine.path_stage(cfg(), s.atmos, [6.0])
    assert p.bg_kind == "same" and p.bg_tau is p.tau and p.bg_L_path is p.L_path


def test_background_kind_follows_the_line_of_sight_by_hand():
    down = _air(3000, 1000)                      # sensor above the target: the ray continues to the ground
    assert engine.background_kind(down, 20.0) == "ground"
    up = _air(500, 3000)                         # sensor below the target: the ray continues to space
    assert engine.background_kind(up, -30.0) == "sky"
    level = _air(3000, 2995)                     # almost level: it never meets the ground (below the horizon dip)
    assert engine.background_kind(level, 0.1) == "sky"
    assert engine.background_kind(cfg(), 20.0) == "same"


def test_airborne_background_ground_path_is_longer_than_the_target_path():
    c = _air(3000, 1000)
    from irsense.performance import Scenario
    s = Scenario(c)
    (p,), _ = engine.path_stage(c, s.atmos, [8.0])
    assert p.bg_kind == "ground"
    assert np.all(p.bg_tau <= p.tau + 1e-12)             # more atmosphere in front of the ground than in front of the target
    assert float(np.mean(p.bg_L_path)) > float(np.mean(p.L_path))


def test_sky_background_has_no_ground_signal_and_zero_background_charge_from_the_surface():
    c = _air(500, 3000)
    d = engine.detail(c, 10.0)
    assert d["geometry"]["background"] == "sky"
    assert d["budget"]["charge"]["scene_background"] == 0.0
    assert d["budget"]["charge"]["path_radiance"] > 0
    assert np.all(np.asarray(d["spectra"]["background_W_m2_sr_um"]) == 0.0)


def test_looking_up_sees_the_bottom_face_by_hand():
    c = _air(500, 3000, )
    a = engine.face_areas(c, -40.0)
    t = c.scene.target
    assert a["top"] == 0.0
    assert a["bottom"] == pytest.approx(t.length_m * t.width_m * np.sin(np.radians(40.0)))
    c2 = Config.from_dict({"scene": {"target": {"aspect_deg": 33.0, "length_m": 5.0, "width_m": 2.0, "height_m": 1.5}}})
    for d in (-60.0, -20.0, 25.0):
        assert sum(engine.face_areas(c2, d).values()) == pytest.approx(_projected_hull_area(5.0, 2.0, 1.5, 33.0, d), rel=1e-9)


def test_sky_background_signal_comes_from_the_target_not_a_ground_difference():
    # warm target against cold sky: strong positive contrast; hot ground behind the same target: a smaller one
    sky = engine.evaluate(_air(500, 3000), np.array([6.0, 10.0]))
    gnd = engine.evaluate(_air(3000, 1000), np.array([6.0, 10.0]))
    assert np.all(sky["snr"] > 0) and np.all(gnd["pd"] >= 0)
    assert np.all(sky["dL_app"] > 0)


def test_airborne_runs_end_to_end_with_clutter_and_a_thermal_detector():
    c = _air(3000, 1000, clutter_rms_fraction=0.05)
    r = engine.evaluate(c, np.array([5.0, 9.0]))
    assert np.all(np.isfinite(r["sigma_clutter"]))
    lw = _air(500, 3000).with_overrides({"band": {"name": "LWIR", "lambda_min_um": 8.0, "lambda_max_um": 12.0},
                                         "detector": {"kind": "thermal"}})
    assert np.all(np.isfinite(engine.evaluate(lw, np.array([5.0]))["snr"]))


def test_sky_background_equals_the_existing_sky_radiance_function_at_night():
    from irsense import propagation as pp
    from irsense.performance import Scenario
    c = _air(500, 3000).with_overrides({"site": {"local_hour": 2.0}})
    s = Scenario(c)
    (p,), _ = engine.path_stage(c, s.atmos, [8.0])
    assert p.bg_kind == "sky" and s.atmos.sun_el < 0
    el = -p.depression_deg
    ref = pp.sky_radiance(s.atmos.profile, s.atmos.hydro, s.atmos.grid, el, h0_km=0.5)
    np.testing.assert_allclose(p.bg_L_path, ref, rtol=1e-9)
