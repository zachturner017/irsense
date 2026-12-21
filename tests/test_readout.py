"""Readout model (Wyrmsight Chapter 4, E2): readout time, frame-rate limit, integration cap, windowing; and its use on
the IRST page, which is off by default so no existing result moves."""
import numpy as np
import pytest

from irsense import irst, readout
from irsense import irst_attribution as ia
from irsense.irst_config import IrstConfig


def test_readout_time_by_hand():
    assert readout.readout_time_s(512, 640, 4, 10.0) == pytest.approx(512 * 640 / 4e7)
    assert readout.readout_time_s(512, 640, 8, 10.0) == pytest.approx(readout.readout_time_s(512, 640, 4, 20.0))
    with pytest.raises(ValueError):
        readout.readout_time_s(0, 640, 4, 10.0)


def test_modes_at_their_limits():
    t = 5e-3
    assert readout.max_frame_rate_hz(t, "off") == float("inf")
    assert readout.max_frame_rate_hz(t, "iwr") == pytest.approx(200.0)
    assert readout.max_frame_rate_hz(t, "itr", 5e-3) == pytest.approx(100.0)              # integrate, then read
    assert readout.max_frame_rate_hz(t, "iwr", 8e-3) == pytest.approx(125.0)              # the longer of the two
    assert readout.integration_cap_s(100.0, t, "itr") == pytest.approx(5e-3)
    assert readout.integration_cap_s(100.0, t, "iwr") == pytest.approx(1e-2)
    assert readout.integration_cap_s(200.0, t, "itr") == 0.0                             # a frame that is all readout
    with pytest.raises(ValueError):
        readout.max_frame_rate_hz(t, "rolling")


def test_apply_clamps_and_windows():
    off = readout.apply(1000.0, 512, 640, "off", 4, 10.0)
    assert off["frame_rate_hz"] == 1000.0 and not off["clamped"] and off["t_int_cap_s"] == pytest.approx(1e-3)
    full = readout.apply(1000.0, 512, 640, "iwr", 4, 10.0)
    assert full["clamped"] and full["frame_rate_hz"] == pytest.approx(1 / (512 * 640 / 4e7))
    win = readout.apply(1000.0, 512, 640, "iwr", 4, 10.0, window_rows=64)
    assert win["rows_used"] == 64 and win["t_read_s"] == pytest.approx(full["t_read_s"] / 8)
    assert win["frame_rate_hz"] == pytest.approx(8 * full["frame_rate_hz"])               # an eighth of the rows: 8x faster
    with pytest.raises(ValueError):
        readout.apply(100.0, 512, 640, "iwr", 4, 10.0, window_rows=600)


BASE = {"geometry": {"range_num": 10}}


def _run(**over):
    d = {k: dict(v) for k, v in BASE.items()}
    for k, v in over.items():
        d.setdefault(k, {}).update(v)
    return IrstConfig.from_dict(d)


def test_readout_off_changes_nothing():
    a = irst.evaluate(_run())
    b = irst.evaluate(_run(readout={"mode": "off", "outputs": 1, "pixel_clock_mhz": 0.1}))
    assert a["snr"] == b["snr"] and a["headline"] == b["headline"]
    assert a["readout"]["mode"] == "off" and not a["readout"]["clamped"]


def test_integrate_then_read_shortens_the_integration():
    iwr = irst.evaluate(_run(readout={"mode": "iwr"}))
    itr = irst.evaluate(_run(readout={"mode": "itr"}))
    t_read = itr["readout"]["t_read_s"]
    assert np.allclose(np.array(itr["t_int_ms"]), np.minimum(np.array(iwr["t_int_ms"]), (1 / 100.0 - t_read) * 1e3))
    assert np.all(np.array(itr["snr"]) <= np.array(iwr["snr"]) + 1e-12)


def test_too_fast_a_frame_rate_is_clamped_and_flagged():
    r = irst.evaluate(_run(readout={"mode": "iwr"}, detection={"frame_rate_hz": 1000.0}))
    ro = r["readout"]
    assert ro["clamped"] and ro["requested_frame_rate_hz"] == 1000.0 and ro["frame_rate_hz"] == pytest.approx(ro["max_frame_rate_hz"])
    assert r["headline"]["looks_per_s"] == pytest.approx(ro["frame_rate_hz"])          # false alarms follow the real rate
    assert any(n["label"] == "frame rate limited by readout" for n in r["notices"])


def test_a_window_narrows_the_view_and_reads_faster():
    full = irst.evaluate(_run(readout={"mode": "iwr"}, detection={"frame_rate_hz": 1000.0}))
    win = irst.evaluate(_run(readout={"mode": "iwr", "window_rows": 128}, detection={"frame_rate_hz": 1000.0}))
    assert win["headline"]["fov_deg"][1] == pytest.approx(full["headline"]["fov_deg"][1] / 4)
    assert win["headline"]["n_pixels"] == full["headline"]["n_pixels"] // 4
    assert win["readout"]["frame_rate_hz"] == pytest.approx(4 * full["readout"]["frame_rate_hz"])
    with pytest.raises(ValueError, match="window_rows"):
        _run(readout={"window_rows": 9999})


@pytest.mark.parametrize("over", [
    {"readout": {"mode": "itr"}},
    {"readout": {"mode": "iwr", "window_rows": 64}, "detection": {"frame_rate_hz": 1000.0}},
    {"readout": {"mode": "itr"}, "scan": {"mode": "panoramic"}},
])
def test_attribution_reproduces_the_readout(over):
    c = _run(**over)
    r = irst.evaluate(c)
    s = np.array(r["snr"], float)
    ok = np.isfinite(s)
    p = ia.parts(c, np.array(r["ranges_km"], float)[ok])
    np.testing.assert_allclose(ia.snr(p), s[ok], rtol=1e-12)
    np.testing.assert_allclose(ia.pd(p), np.array(r["pd"], float)[ok], rtol=1e-12, atol=1e-15)


def test_a_readout_change_is_attributed_to_the_sensor():
    a = ia.attribute(_run(readout={"mode": "iwr"}), _run(readout={"mode": "itr"}))
    eff = {x["stage"]: x["effect"] for x in a["stages"]}
    assert a["separable"] and eff["sensor"] < 0
    assert all(v == 0.0 for k, v in eff.items() if k not in ("sensor", "blur", "clutter"))
