"""Validity envelope: amber notices outside the fitted / validated ranges, none for the default."""
import numpy as np

from irsense import validity
from irsense.atmosphere import DATA_DIR
from irsense.config import Config


def _modules(cfg):
    return [n["module"] for n in validity.check(cfg)]


def test_envelope_read_from_data_files():
    env = validity.envelope()
    v = np.load(DATA_DIR / "lblrtm_validation.npz")
    assert env["reference"] == "LBLRTM" and env["n_paths"] == v["kind"].size
    assert env["altitude_km"] == (float(min(v["h1"].min(), v["h2"][v["kind"] == "air"].min())),
                                  float(max(v["h1"].max(), v["h2"][v["kind"] == "air"].max())))
    nu = np.load(DATA_DIR / "molecular_band_model.npz")["nu"]
    assert np.isclose(env["band_um"][0], 1e4 / nu.max())


def test_envelope_without_the_lblrtm_file_is_the_lowtran7_one(monkeypatch):
    monkeypatch.setattr(validity, "lblrtm_reference", lambda: None)
    validity.envelope.cache_clear()
    try:
        env = validity.envelope()
        v = np.load(DATA_DIR / "lowtran_validation.npz")
        assert env["n_paths"] == v["itype"].size and env["altitude_km"] == (float(v["h1"].min()), float(v["h1"].max()))
    finally:
        monkeypatch.undo()
        validity.envelope.cache_clear()


def test_default_config_is_inside_the_envelope():
    assert validity.check(Config()) == []


def test_altitude_outside_validation():
    hi = validity.envelope()["altitude_km"][1]
    cfg = Config().with_overrides({"platform": {"altitude_agl_m": (hi + 1.0) * 1000}})
    notes = validity.check(cfg)
    assert any("platform.altitude_agl_m" in n["keys"] and n["level"] == "amber" for n in notes)


def test_band_outside_fit(monkeypatch):
    # The shipped model reaches below the control's own limit, so use the narrower Phase 0 fit.
    from irsense import atmosphere as atm
    monkeypatch.setattr(validity, "lblrtm_reference", lambda: None)
    with atm.use_band_model(atm.LOWTRAN7_BAND_MODEL_FILE):
        validity.envelope.cache_clear()
        try:
            lo = validity.envelope()["band_um"][0]
            cfg = Config().with_overrides({"band": {"lambda_min_um": lo - 0.05}})
            notes = [n for n in validity.check(cfg) if "MolecularBandModel" in n["module"]]
            assert notes and notes[0]["keys"] == ["band.lambda_min_um"]
        finally:
            validity.envelope.cache_clear()
    validity.envelope.cache_clear()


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


# ---- Phase 4: envelope from the LBLRTM reference, when installed -------------------------------
import pytest  # noqa: E402


@pytest.fixture
def lbl(monkeypatch, fake_ref):
    def install(ref):
        monkeypatch.setattr(validity, "lblrtm_reference", lambda: ref)
        validity.envelope.cache_clear()
    yield install
    monkeypatch.undo()
    validity.envelope.cache_clear()


def test_envelope_uses_lblrtm_bounds_when_the_file_exists(lbl, fake_ref):
    lbl(fake_ref())
    env = validity.envelope()
    assert env["reference"] == "LBLRTM" and env["n_paths"] == 3
    assert env["altitude_km"] == (2.0, 14.0)                      # h1 of every path and h2 of the air path
    assert env["horizontal_km"] == (120.0, 150.0)
    assert env["depression_deg"] == (6.0, 6.0) and env["missed_bands"] == {}


def test_range_beyond_the_longest_validated_path_is_flagged_only_against_lblrtm(lbl, fake_ref):
    cfg = Config().with_overrides({"platform": {"ranges": {"stop_km": 200.0}}})
    lbl(None)                                                                                # LOWTRAN7 case
    assert not any("sweep goes to" in n["reason"] for n in validity.check(cfg))
    lbl(fake_ref())
    notes = validity.check(cfg)
    assert any("sweep goes to" in n["reason"] and "150" in n["reason"] and "LBLRTM" in n["reason"]
               for n in notes)


def test_band_that_misses_its_target_is_flagged_for_a_config_that_uses_it(lbl, fake_ref):
    lbl(fake_ref(rms_offset_swir=0.05))                          # 3.7-4.2 um window off by 0.05 > 0.02
    env = validity.envelope()
    assert "MWIR window 3.7-4.2 um" in env["missed_bands"]
    cfg = Config().with_overrides({"band": {"lambda_min_um": 3.7, "lambda_max_um": 4.2}})
    assert any("misses its target" in n["reason"] for n in validity.check(cfg))
    cfg_lw = Config().with_overrides({"band": {"lambda_min_um": 8.0, "lambda_max_um": 12.0}})
    assert not any("misses its target" in n["reason"] for n in validity.check(cfg_lw))


def test_engine_grid_follows_the_band_models_fitted_range(monkeypatch):
    from irsense import atmosphere as atm
    from irsense import engine
    cfg = Config().with_overrides({"band": {"lambda_min_um": 2.0, "lambda_max_um": 2.4}})
    assert engine.grid_bounds(cfg)[1] == pytest.approx(1e4 / 1.85, abs=5.0)  # 2.0 um minus the 0.15 um SWIR margin
    with atm.use_band_model(atm.LOWTRAN7_BAND_MODEL_FILE):
        assert engine.grid_bounds(cfg)[1] == 5010.0                   # the Phase 0 model stops at 5010 cm^-1
