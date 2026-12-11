"""Validity envelope: amber notices outside the fitted / validated ranges, none for the default."""
import numpy as np

from irsense import validity
from irsense.atmosphere import DATA_DIR
from irsense.config import Config


def _modules(cfg):
    return [n["module"] for n in validity.check(cfg)]


def test_envelope_read_from_data_files():
    env = validity.envelope()
    v = np.load(DATA_DIR / "lowtran_validation.npz")
    assert env["n_paths"] == v["itype"].size
    assert env["altitude_km"] == (float(v["h1"].min()), float(v["h1"].max()))
    nu = np.load(DATA_DIR / "molecular_band_model.npz")["nu"]
    assert np.isclose(env["band_um"][0], 1e4 / nu.max())


def test_default_config_is_inside_the_envelope():
    assert validity.check(Config()) == []


def test_altitude_outside_validation():
    hi = validity.envelope()["altitude_km"][1]
    cfg = Config().with_overrides({"platform": {"altitude_agl_m": (hi + 1.0) * 1000}})
    notes = validity.check(cfg)
    assert any("platform.altitude_agl_m" in n["keys"] and n["level"] == "amber" for n in notes)


def test_band_outside_fit():
    lo = validity.envelope()["band_um"][0]
    cfg = Config().with_overrides({"band": {"lambda_min_um": lo - 0.05}})
    notes = [n for n in validity.check(cfg) if "MolecularBandModel" in n["module"]]
    assert notes and notes[0]["keys"] == ["band.lambda_min_um"]


def test_wfe_beyond_approximation():
    cfg = Config().with_overrides({"optics": {"wfe_rms_waves_at_band_center": 0.25}})
    assert "optics.py (mtf_wfe)" in _modules(cfg)


def test_low_sun_notice():
    from irsense import scene as sc
    c = Config()
    hours = np.arange(0, 24, 0.25)
    el = [sc.sun_position(c.site.lat_deg, c.site.day_of_year, h)[0] for h in hours]
    h = next(h for h, e in zip(hours, el) if 1.0 < e < validity.LOW_SUN_DEG)
    cfg = c.with_overrides({"site": {"local_hour": float(h)}})
    assert any("solar" in m for m in _modules(cfg))


def test_shallow_and_steep_slant_paths():
    d_lo, d_hi = validity.envelope()["depression_deg"]
    far = Config().with_overrides({"platform": {"ranges": {"stop_km": 200.0}}})
    assert any("longest range" in n["reason"] for n in validity.check(far))
    near = Config().with_overrides({"platform": {"ranges": {"start_km": 0.5}}})
    h = near.platform.altitude_agl_m / 1000
    if np.degrees(np.arcsin(min(1, h / 0.5))) > d_hi:
        assert any("shortest range" in n["reason"] for n in validity.check(near))


def test_saturation_notice():
    from irsense import engine
    ok = engine.evaluate(Config())
    assert validity.result_notices(ok) == []
    sat = engine.evaluate(Config().with_overrides({"detector": {"integration_time_ms": 20.0}}))
    n = validity.result_notices(sat)
    assert n and "over-fills" in n[0]["reason"] and "detector.integration_time_ms" in n[0]["keys"]
