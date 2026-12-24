"""IRST stage attribution ("what changed" on the IRST page): limits and exact reproduction of irst.evaluate."""
import numpy as np
import pytest

from irsense import explain, irst
from irsense import irst_attribution as ia
from irsense.irst_config import IrstConfig

FAST = {"geometry": {"range_num": 14}}
CASES = {
    "sky, staring": {},
    "ground behind": {"geometry": {"sensor_altitude_m": 3000.0, "source_altitude_m": 500.0, "range_start_km": 4.0}},
    "sea with glint": {"geometry": {"sensor_altitude_m": 3000.0, "source_altitude_m": 50.0, "range_start_km": 4.0},
                       "background": {"kind": "sea"}, "site": {"local_hour": 12.0}},
    "cloud with edges": {"geometry": {"sensor_altitude_m": 2000.0, "source_altitude_m": 2000.0},
                         "background": {"kind": "cloud", "cloud_height_m": 2500.0}},
    "panoramic, fluctuating": {"scan": {"mode": "panoramic"}, "source": {"fluctuation": "lognormal"}},
    "step-stare, no clutter": {"scan": {"mode": "step_stare"}, "clutter": {"clutter_rms_fraction": 0.0}},
    "uncooled crystal, cloud with edges": {
        "band": {"name": "LWIR", "lambda_min_um": 8.0, "lambda_max_um": 12.0, "edge_width_um": 0.1}, "detector": {"kind": "thermal"},
        "geometry": {"sensor_altitude_m": 2000.0, "source_altitude_m": 2000.0}, "background": {"kind": "cloud", "cloud_height_m": 2500.0}},
    "uncooled crystal, panoramic": {
        "band": {"name": "LWIR", "lambda_min_um": 8.0, "lambda_max_um": 12.0, "edge_width_um": 0.1}, "detector": {"kind": "thermal"},
        "scan": {"mode": "panoramic"}},
    "too few looks": {"scan": {"mode": "panoramic", "scan_rate_deg_s": 700.0}, "detection": {"confirm_m": 3, "confirm_n": 3}},
}


def cfg(ov=None):
    from irsense.guided import merge
    return IrstConfig().with_overrides(merge(FAST, ov or {}))


@pytest.fixture(scope="module")
def base():
    return cfg()


@pytest.mark.parametrize("name", list(CASES))
def test_parts_reproduce_irst_evaluate(name):
    c = cfg(CASES[name])
    r = irst.evaluate(c)
    s = np.array(r["snr"], dtype=float)
    ok = np.isfinite(s)
    p = ia.parts(c, np.array(r["ranges_km"], float)[ok])
    np.testing.assert_allclose(ia.snr(p), s[ok], rtol=1e-12)
    np.testing.assert_allclose(ia.pd(p), np.array(r["pd"], float)[ok], rtol=1e-12, atol=1e-15)


def test_too_few_looks_gives_zero_pd():
    c = cfg(CASES["too few looks"])
    p = ia.parts(c, irst.evaluate(c)["ranges_km"])
    assert not p.threshold[3] and np.all(ia.pd(p) == 0.0)


def test_identical_configs_attribute_nothing(base):
    a = ia.attribute(base, base)
    assert a["separable"] and a["total"] == 0.0 and a["interaction"] == 0.0
    assert all(s["effect"] == 0.0 and not s["changed"] for s in a["stages"])


@pytest.mark.parametrize("ov,stage,sign", [
    ({"source": {"temperature_k": 340.0}}, "source", +1),
    ({"source": {"area_m2": 0.05}}, "source", -1),
    ({"detection": {"false_alarms_per_hour": 100.0}}, "threshold", +1),
    # 3-of-3 at the same false-alarm rate allows a lower per-look threshold; its net sign is not asserted
    ({"detection": {"confirm_m": 3, "confirm_n": 3}}, "threshold", None),
    ({"clutter": {"clutter_rms_fraction": 0.05}}, "clutter", -1),
    ({"detector": {"read_noise_e": 400.0}}, "sensor", -1),
])
def test_single_stage_change_is_attributed_in_full(base, ov, stage, sign):
    """Only one stage differs: old with it swapped is the new design, so its effect is the whole total."""
    a = ia.attribute(base, base.with_overrides(ov))
    assert [s["stage"] for s in a["stages"] if s["changed"]] == [stage]
    eff = next(s["effect"] for s in a["stages"] if s["stage"] == stage)
    assert eff == pytest.approx(a["total"], rel=1e-12) and a["total"] != 0
    if sign is not None:
        assert np.sign(a["total"]) == sign
    assert a["interaction"] == pytest.approx(0.0, abs=1e-9)


def test_humid_air_costs_mostly_transmission(base):
    new = base.with_overrides({"atmosphere": {"model": "tropical", "air_temp_c": 30.0, "rh_pct": 85.0}})
    a = ia.attribute(base, new)
    eff = {s["stage"]: s for s in a["stages"]}
    assert {s for s in eff if eff[s]["changed"]} == {"source", "transmission", "background"}      # the source reflects the new sky
    assert eff["transmission"]["effect"] < 0 and a["total"] < 0


def test_altitude_change_moves_the_path_stages_only(base):
    new = base.with_overrides({"geometry": {"sensor_altitude_m": 4000.0}})
    changed = {s["stage"] for s in ia.attribute(base, new)["stages"] if s["changed"]}
    assert {"transmission", "background"} <= changed <= {"transmission", "background", "blur", "clutter"}


def test_swapping_every_stage_gives_the_new_design(base):
    new = base.with_overrides({"atmosphere": {"rh_pct": 80.0}, "source": {"temperature_k": 330.0},
                               "detection": {"false_alarms_per_hour": 10.0}, "optics": {"jitter_urad_rms": 20.0}})
    R = irst.evaluate(new)["ranges_km"]
    a, b = ia.parts(base, R), ia.parts(new, R)
    p = a
    for s in ia.STAGES:
        p = ia.swap(p, b, s)
    np.testing.assert_array_equal(ia.snr(p), ia.snr(b))
    np.testing.assert_array_equal(ia.pd(p), ia.pd(b))


def test_signal_is_linear_in_source_intensity(base):
    """Doubling the area, light sent and light hidden alike, doubles the brightest-pixel signal; with no clutter, at long range where the signal's
    own shot noise is small against the background's, the SNR doubles to within that shot-noise term (0.2 % here)."""
    c = base.with_overrides({"clutter": {"clutter_rms_fraction": 0.0}, "geometry": {"range_start_km": 150.0}})
    R = irst.evaluate(c)["ranges_km"]
    p = ia.parts(c, R)
    from dataclasses import replace
    q = replace(p, I_nu=2.0 * p.I_nu, A_hid=2.0 * p.A_hid)
    r = ia.snr(q) / ia.snr(p)
    assert np.all(r < 2.0) and np.all(r > 1.995)            # the signal's shot noise only ever lowers it


def test_threshold_shift_in_db_is_hand_computable(base):
    """When Pd >= 0.9 to the end of the sweep the metric is 20 log10(SNR/k) at the detail range; a false-alarm change
    alone moves it by exactly 20 log10(k_old / k_new)."""
    short = base.with_overrides({"geometry": {"range_start_km": 5.0, "range_stop_km": 20.0}})
    new = short.with_overrides({"detection": {"false_alarms_per_hour": 0.01}})
    a = ia.attribute(short, new)
    assert a["metric"] == "snr_db"
    R = irst.evaluate(new)["ranges_km"]
    k0, k1 = ia.parts(short, R).threshold[0], ia.parts(new, R).threshold[0]
    assert a["total"] == pytest.approx(20 * np.log10(k0 / k1), rel=1e-12)


def test_band_change_is_not_separable(base):
    a = ia.attribute(base, base.with_overrides({"band": {"lambda_min_um": 3.6}}))
    assert not a["separable"] and a["stages"] == [] and "band" in a["reason"] and a["total"] != 0


def test_no_line_of_sight_is_reported(base):
    low = base.with_overrides({"geometry": {"sensor_altitude_m": 15000.0, "source_altitude_m": 0.0,
                                            "range_start_km": 1.0, "range_stop_km": 10.0}})
    a = ia.attribute(low, low)
    assert not a["separable"] and "line of sight" in a["reason"]
    with pytest.raises(ValueError, match="line of sight"):
        ia.parts(low, [1.0, 20.0])


def test_confidence_tag_exists():
    t = explain.confidence()["irst_attribution"]
    assert t["level"] == "unchecked" and "irst_attribution.py" in t["text"]


def test_the_imager_attribution_is_unchanged():
    """The new module only imports from attribution.py; the imager's stage names stay as they were."""
    from irsense import attribution
    assert attribution.STAGES == ("surface", "transmission", "path", "blur", "sensor", "threshold")


def test_cooled_to_uncooled_is_all_sensor():
    lw = {"band": {"name": "LWIR", "lambda_min_um": 8.0, "lambda_max_um": 12.0, "edge_width_um": 0.1},
          "clutter": {"clutter_rms_fraction": 0.0}}
    cooled = {**lw, "detector": {"qe_cut_off_um": 12.4, "qe_edge_um": 0.3, "dark_current_e_s": 3.0e7, "read_noise_e": 300.0,
                                 "full_well_e": 2.0e7, "integration_time_ms": "auto"}}
    a = ia.attribute(cfg(cooled), cfg({**lw, "detector": {"kind": "thermal"}}))
    assert a["separable"]
    eff = {x["stage"]: x["effect"] for x in a["stages"]}
    assert eff["sensor"] < 0 and all(v == 0.0 for k, v in eff.items() if k not in ("sensor", "blur"))


def test_foggy_air_dims_the_hidden_background_with_the_source():
    """The source and the background it hides are seen through the same air, so swapping in thick air alone never turns
    a brighter source into a darker one."""
    c = cfg(CASES["ground behind"]).with_overrides({"source": {"temperature_k": 330.0}})
    foggy = c.with_overrides({"atmosphere": {"visibility_km": 2.0}})
    R = irst.evaluate(c)["ranges_km"]
    a, b = ia.parts(c, R), ia.parts(foggy, R)
    both = np.asarray(ia.snr(ia.swap(a, b, "transmission")))
    assert np.all(ia.snr(a) > 0) and np.all(both > 0) and np.all(both < ia.snr(a))
