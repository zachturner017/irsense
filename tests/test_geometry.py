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
