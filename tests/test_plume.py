"""Glowing gas (Wyrmsight Chapter 4, E3): the Ember wyrm's breath plume. Illustrative band shapes, checked at their
limits and for the behaviour the game teaches: the Middle Glow catches the breath, the Far Glow barely does, and the
cold air swallows the centre of the CO₂ band so only its wings arrive."""
import numpy as np
import pytest

from irsense import engine, irst, plume
from irsense import irst_attribution as ia
from irsense.bands import BAND_PRESETS
from irsense.irst_config import IrstConfig
from irsense.radiometry import make_grid, planck_nu

NU = make_grid().nu


def test_emissivity_is_zero_off_the_bands_and_one_when_thick():
    e = plume.emissivity(NU, 1000.0, 3.0, 1.0)
    assert np.all((e >= 0) & (e <= 1))
    lam = 1e4 / NU
    assert np.all(e[(lam > 8.0) & (lam < 12.0)] < 1e-12)                       # nothing in the Far Glow
    thick = plume.emissivity(np.array([plume.CO2_CENTRE_CM, plume.CO2_HEAD_CM]), 1000.0, 50.0, 0.0)
    assert np.allclose(thick, 1.0)
    I = plume.intensity_nu(np.array([plume.CO2_CENTRE_CM]), 1000.0, 2.0, 50.0, 0.0)
    assert I[0] == pytest.approx(2.0 * planck_nu(np.array([plume.CO2_CENTRE_CM]), 1000.0)[0])   # a blackbody there


def test_hotter_gas_has_wider_bands():
    wing = np.array([2200.0, 3500.0])                                          # the CO₂ red wing and the H₂O band edge
    cool, hot = plume.band_depth(wing, 800.0, 3.0, 1.0), plume.band_depth(wing, 1500.0, 3.0, 1.0)
    assert np.all(hot > cool)
    centre = np.array([plume.CO2_CENTRE_CM, plume.H2O_CENTRE_CM])
    assert np.allclose(plume.band_depth(centre, 800.0, 3.0, 1.0), plume.band_depth(centre, 1500.0, 3.0, 1.0))


def _cfg(band, pl, **extra):
    b = BAND_PRESETS[band]["overrides"]
    d = {"band": b["band"], "detector": b["detector"],
         "geometry": {"sensor_altitude_m": 3000.0, "source_altitude_m": 500.0, "range_start_km": 3.0, "range_stop_km": 55.0, "range_num": 12},
         "source": {"temperature_k": 305.0, "emissivity": 0.9, "area_m2": 6.0, "plume": pl}, "optics": {"aperture_diameter_m": 0.025}}
    for k, v in extra.items():
        d.setdefault(k, {}).update(v)
    return IrstConfig.from_dict(d)


def test_plume_off_changes_nothing():
    a = irst.evaluate(_cfg("MWIR", False))
    b = irst.evaluate(_cfg("MWIR", False, source={"plume_temperature_k": 2000.0, "plume_area_m2": 50.0}))
    assert a["snr"] == b["snr"]
    assert not any(n["label"] == "illustrative plume" for n in a["notices"])


def test_the_middle_glow_catches_the_breath_and_the_far_glow_barely():
    mw0, mw1 = (np.array(irst.evaluate(_cfg("MWIR", p))["snr"], float) for p in (False, True))
    lw0, lw1 = (np.array(irst.evaluate(_cfg("LWIR", p))["snr"], float) for p in (False, True))
    assert np.all(mw1 > 2.0 * mw0)                                             # the breath more than doubles the signal
    assert np.all(lw1 >= lw0) and np.all(lw1 < 1.01 * lw0)                     # under 1 % in the Far Glow
    r = irst.evaluate(_cfg("MWIR", True))
    assert any(n["label"] == "illustrative plume" for n in r["notices"])


def test_the_cold_air_swallows_the_band_centre_and_the_wings_arrive():
    c = irst.to_imager_config(_cfg("MWIR", True))
    atmos, _ = engine.atmos_stage(c)
    paths, _ = engine.path_stage(c, atmos, np.array([3.0, 30.0]))
    g = atmos.grid
    I = plume.intensity_nu(g.nu, 1000.0, 2.0, 3.0, 1.0)
    centre = (g.nu > 2300) & (g.nu < 2380)
    wings = ((g.nu > 2100) & (g.nu <= 2250)) | ((g.nu >= 2380) & (g.nu < 2450))
    kept = [(g.integrate(I * p.tau * centre) / g.integrate(I * centre), g.integrate(I * p.tau * wings) / g.integrate(I * wings))
            for p in paths]
    assert kept[0][0] < 1e-3 and kept[0][1] > 0.3                              # 3 km: the centre is gone, the wings carry
    assert kept[1][1] < kept[0][1]                                             # and they thin with range


def test_attribution_reproduces_the_plume_and_calls_it_the_source():
    c = _cfg("MWIR", True)
    r = irst.evaluate(c)
    s = np.array(r["snr"], float)
    ok = np.isfinite(s)
    p = ia.parts(c, np.array(r["ranges_km"], float)[ok])
    np.testing.assert_allclose(ia.snr(p), s[ok], rtol=1e-12)
    a = ia.attribute(_cfg("MWIR", False), c)
    eff = {x["stage"]: x["effect"] for x in a["stages"]}
    assert eff["source"] != 0 and all(v == 0.0 for k, v in eff.items() if k != "source")


def test_the_ember_wyrm_breathes_on_the_irst_page():
    from irsense.wyrmsight.loader import load_campaign
    b = load_campaign().breeds["ember-wyrm"]
    src = b.overrides["irst"]["source"]
    assert src["plume"] is True and src["temperature_k"] == 320.0 and src["plume_temperature_k"] == 1000.0
