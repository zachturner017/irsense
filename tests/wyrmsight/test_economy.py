"""The economy (Chapter 3 plan C3-1 and C3-2): design rules that close the optics free lunches, SWaP-C prices and the
carry limit. Game-layer rules of thumb, checked at their limits; none of it touches the engine."""
from __future__ import annotations

import copy
import math

import pytest
import yaml

from irsense.wyrmsight import economy as E
from irsense.wyrmsight import judge as J
from irsense.wyrmsight.loader import DATA_DIR, load_campaign, page_config
from irsense.wyrmsight.solve import reference_ledger

ECO = E.load()
RAW = yaml.safe_load((DATA_DIR / E.ECONOMY_FILE).read_text(encoding="utf-8"))


def _imposed(imp, key):
    return next((r for r in imp if r["key"] == key), None)


def test_every_rule_has_a_line_for_the_player():
    assert set(ECO.texts) == set(E.RULE_IDS) and all(t.endswith(".") for t in ECO.texts.values())


@pytest.mark.parametrize("mutate, match", [
    (lambda d: d["rules"].pop("gimbal"), "rules must be exactly"),
    (lambda d: d["rules"]["wavefront_floor"].update(waves=0), "waves"),
    (lambda d: d["rules"]["elements"].update(per_element=1.2), "at most 1"),
    (lambda d: d["rules"]["elements"]["by_f_number"].append({"f_number_below": 9, "elements": 1}), "last row"),
    (lambda d: d["rules"]["gimbal"].update(default="wobbly"), "default"),
    (lambda d: d["swapc"]["gimbals"].pop("fine"), "every gimbal grade"),
    (lambda d: d["carry_limit_kg"].update({"copper-drake": -1}), "positive"),
    (lambda d: d["rules"]["cold_stop"].update(text=""), "one line"),
])
def test_broken_economy_is_refused(mutate, match):
    d = copy.deepcopy(RAW)
    mutate(d)
    with pytest.raises(E.EconomyError, match=match):
        E.parse(d)


def test_elements_by_f_number_at_the_row_edges():
    assert [E.elements_for(ECO, F) for F in (1.0, 1.39, 1.4, 1.99, 2.0, 3.99, 4.0, 20.0)] == [5, 5, 4, 4, 3, 3, 2, 2]


def test_wavefront_floor_rises_for_fast_wide_glass():
    ref = E.wavefront_floor(ECO, 0.05, 4.0)
    assert ref == pytest.approx(0.05)
    assert E.wavefront_floor(ECO, 0.05, 2.0) == pytest.approx(0.10)          # twice as fast: twice the floor
    assert E.wavefront_floor(ECO, 0.20, 4.0) == pytest.approx(0.10)          # four times as wide: twice the floor
    assert E.wavefront_floor(ECO, 0.025, 12.0) < 0.05


def test_cold_shield_geometry_at_its_limits():
    assert E.cold_shield_efficiency(2.0, 2.0) == 1.0 and E.cold_shield_efficiency(2.0, 1.0) == 1.0
    assert E.cold_shield_efficiency(2.0, 1e9) == pytest.approx(1 - 1 / 16)   # a pinhole: only the stop's cone is open
    vals = [E.cold_shield_efficiency(2.0, F) for F in (2.5, 4, 8, 16)]
    assert vals == sorted(vals, reverse=True) and all(0.9 < v < 1 for v in vals)


def test_rules_close_the_free_lunches():
    """Fast glass: the cold stop clips it to F/2, transmission falls with the element count, the wavefront floor rises;
    jitter comes from the gimbal grade, whatever the design asked for."""
    ov = {"optics": {"aperture_diameter_m": 0.1, "focal_length_m": 0.1, "wfe_rms_waves_at_band_center": 0.0,
                     "transmission": 1.0, "jitter_urad_rms": 0.0, "cold_shield_efficiency": 1.0}}
    out, imp = E.apply_rules("irst", ov)
    cfg = page_config("irst", out)
    assert cfg.optics.aperture_diameter_m == pytest.approx(0.05)              # f / F_stop
    assert _imposed(imp, "optics.aperture_diameter_m")["was"] == 0.1
    assert cfg.optics.transmission == pytest.approx(0.96 ** 3)                # F/2 after the stop: three elements
    assert cfg.optics.wfe_rms_waves_at_band_center == pytest.approx(E.wavefront_floor(ECO, 0.05, 2.0), rel=1e-5)
    assert cfg.optics.jitter_urad_rms == 5.0                                  # the default gimbal, steady
    assert cfg.optics.cold_shield_efficiency == 1.0
    _, imp2 = E.apply_rules("irst", ov, gimbal="plain")
    assert _imposed(imp2, "optics.jitter_urad_rms")["value"] == 15.0
    with pytest.raises(E.EconomyError):
        E.apply_rules("irst", ov, gimbal="wobbly")


def test_a_wavefront_error_above_the_floor_is_kept():
    out, imp = E.apply_rules("irst", {"optics": {"aperture_diameter_m": 0.05, "focal_length_m": 0.2, "wfe_rms_waves_at_band_center": 0.15}})
    assert page_config("irst", out).optics.wfe_rms_waves_at_band_center == 0.15
    assert _imposed(imp, "optics.wfe_rms_waves_at_band_center") is None


def test_weight_grows_with_the_aperture_cubed():
    a = E.price("irst", {"optics": {"aperture_diameter_m": 0.035, "focal_length_m": 0.3}})
    b = E.price("irst", {"optics": {"aperture_diameter_m": 0.07, "focal_length_m": 0.3}})
    assert a["elements"] == b["elements"] == 2
    assert b["parts"]["glass"]["weight_kg"] / a["parts"]["glass"]["weight_kg"] == pytest.approx(8, rel=1e-2)
    assert "cooler" in a["parts"]                                             # a cooled MWIR crystal
    assert a["weight_kg"] == pytest.approx(sum(p["weight_kg"] for p in a["parts"].values()), abs=2e-3)
    assert set(a["units"]) == {"weight_kg", "power_w", "size_l", "cost_silver"}


def test_carry_check():
    ok, heavy = E.carry_check(5.9, "copper-drake"), E.carry_check(6.1, "copper-drake")
    assert ok["passed"] and not heavy["passed"] and ok["limit_kg"] == 6.0
    with pytest.raises(E.EconomyError):
        E.carry_check(1.0, "glass-wyrm")


# ----------------------------------------------------------------------------- in the judge
CAMPAIGN = load_campaign()


def test_slice_one_chapters_impose_nothing():
    led = reference_ledger(CAMPAIGN, "ch2-p3-climb")
    v = J.judge(CAMPAIGN, led, "ch2-p3-climb", candidate={"geometry.sensor_altitude_m": 6000.0}, prediction="up")
    assert v["imposed"] == [] and v["swapc"] is None and v["carry"] is None


def test_chapter_three_verdict_shows_rules_weight_and_carry():
    led = reference_ledger(CAMPAIGN, "ch3-p2-aperture")
    v = J.judge(CAMPAIGN, led, "ch3-p2-aperture", candidate={"optics.aperture_diameter_m": 0.07}, prediction="about 8 times")
    assert v["passed"] and v["prediction"]["correct"] is True
    assert {r["rule"] for r in v["imposed"]} >= {"gimbal", "elements", "cold_stop"}
    assert v["swapc"]["weight_kg"] < v["carry"]["limit_kg"] and v["carry"]["passed"]
    heavy = J.judge(CAMPAIGN, led, "ch3-p2-aperture", candidate={"optics.aperture_diameter_m": 0.1}, prediction="about 8 times")
    assert all(r["passed"] for r in heavy["requirements"]) and not heavy["carry"]["passed"] and not heavy["passed"]


def test_preview_carries_the_coin_numbers():
    led = reference_ledger(CAMPAIGN, "ch3-p3-focal")
    p = J.preview(CAMPAIGN, led, "ch3-p3-focal", candidate={"optics.focal_length_m": 0.2})
    assert p["swapc"]["weight_kg"] > 0 and p["carry"]["passed"] and p["imposed"]
    assert p["steps"]["Steaming South"]["revisit_s"] > 0


def test_search_time_grows_with_focal_length():
    led = reference_ledger(CAMPAIGN, "ch3-p3-focal")
    p = CAMPAIGN.puzzles["ch3-p3-focal"]
    v = J.judge(CAMPAIGN, led, p.id, candidate={"optics.focal_length_m": 0.2}, prediction="up")
    assert v["prediction"]["correct"] is True


def test_blur_spot_prediction_and_working():
    led = reference_ledger(CAMPAIGN, "ch3-p1-blur")
    v = J.judge(CAMPAIGN, led, "ch3-p1-blur", answers={"spot": 123.0}, prediction="bigger")
    assert v["passed"] and v["prediction"]["correct"] is True and v["carry"] is None
    a = v["answers"][0]
    assert a["reference"] == pytest.approx(2.4393 * 4.2 * 12, rel=1e-4)
    assert "F" in a["working"]["equation"] and len(a["working"]["steps"]) == 2
    assert math.isclose(J.airy_factor(), 2.4393, rel_tol=1e-4)


# ---- Chapter 4 (C4-2): uncooled crystals, the boiler's fuel, thrift
LW_UNCOOLED = {"band": {"name": "LWIR", "lambda_min_um": 8.0, "lambda_max_um": 12.0}, "detector": {"kind": "thermal"},
               "optics": {"aperture_diameter_m": 0.07, "focal_length_m": 0.2}}


def test_an_uncooled_crystal_has_no_frost_engine_or_cold_stop():
    cooled = E.price("irst", {"optics": {"aperture_diameter_m": 0.07, "focal_length_m": 0.2}})
    warm = E.price("irst", LW_UNCOOLED)
    assert "cooler" in cooled["parts"] and "cooler" not in warm["parts"]
    assert cooled["weight_kg"] - warm["weight_kg"] == pytest.approx(ECO.swapc["cooler"]["weight_kg"], abs=1e-3)
    fast = copy.deepcopy(LW_UNCOOLED)
    fast["optics"]["aperture_diameter_m"] = 0.2                      # F/1: a cooled crystal's cold stop would clip it
    ov, imp = E.apply_rules("irst", fast)
    assert ov["optics"]["aperture_diameter_m"] == 0.2 and not any(r["rule"] == "cold_stop" for r in imp)


def test_fuel_weighs_the_whole_power_draw_over_the_patrol():
    base = E.price("irst", {"optics": {"aperture_diameter_m": 0.07, "focal_length_m": 0.2}})
    four = E.price("irst", {"optics": {"aperture_diameter_m": 0.07, "focal_length_m": 0.2}}, patrol_h=4.0)
    k = ECO.swapc["fuel"]["kg_per_wh"]
    assert "fuel" not in base["parts"] and four["parts"]["fuel"]["weight_kg"] == pytest.approx(k * base["power_w"] * 4.0, abs=1e-3)
    assert four["power_w"] == base["power_w"] and four["patrol_h"] == 4.0
    assert four["weight_kg"] < ECO.carry_limit_kg["copper-drake"]    # Chapter 3's reference design still fits
    warm = E.price("irst", LW_UNCOOLED, patrol_h=4.0)
    saved = four["weight_kg"] - warm["weight_kg"]
    assert saved == pytest.approx(ECO.swapc["cooler"]["weight_kg"] + k * ECO.swapc["cooler"]["power_w"] * 4.0, abs=1e-3)
    with pytest.raises(E.EconomyError, match="patrol_h"):
        E.price("irst", {}, patrol_h=-1.0)


def test_thrift_is_the_tightest_share_of_the_budget():
    sw = E.price("irst", {"optics": {"aperture_diameter_m": 0.07, "focal_length_m": 0.2}})
    t = E.thrift(sw, 3)
    assert t["binding"] == "weight_kg" and t["spend"] == pytest.approx(sw["weight_kg"] / 6.0, abs=1e-4)
    assert t["spend"] == max(t["shares"].values())
    assert [E.thrift_stars((1.0, 0.9, 0.8), x) for x in (0.5, 0.8, 0.85, 0.9, 0.95, 1.0, 1.01)] == [3, 3, 2, 2, 1, 1, 0]
    with pytest.raises(E.EconomyError, match="no budget"):
        E.thrift(sw, 99)


@pytest.mark.parametrize("mutate, match", [
    (lambda d: d.pop("budgets"), "budgets"),
    (lambda d: d["budgets"].update({3: {"weight_kg": 6.0}}), "exactly"),
    (lambda d: d["budgets"].update({"three": {"weight_kg": 1, "power_w": 1, "cost_silver": 1}}), "chapter numbers"),
    (lambda d: d["swapc"].pop("fuel"), "fuel"),
])
def test_broken_budgets_and_fuel_are_refused(mutate, match):
    d = copy.deepcopy(RAW)
    mutate(d)
    with pytest.raises(E.EconomyError, match=match):
        E.parse(d)


@pytest.mark.parametrize("width, stars", [(0.07, 3), (0.08, 2), (0.09, 1), (0.1, 0)])
def test_chapter_three_thrift_stars_trade_against_the_lens_width(width, stars):
    """Thrift stars backfilled to Chapter 3: a wider lens buys reach and costs thrift; over the carry limit nothing."""
    led = reference_ledger(CAMPAIGN, "ch3-p2-aperture")
    v = J.judge(CAMPAIGN, led, "ch3-p2-aperture", candidate={"optics.aperture_diameter_m": width}, prediction="about 8 times")
    assert v["stars"]["thrift"] == stars and v["thrift"]["binding"] == "weight_kg"
    assert v["thrift"]["cutoffs"] == [1.0, 0.9, 0.8]


def test_puzzles_without_thrift_keep_their_stars():
    led = reference_ledger(CAMPAIGN, "ch2-p3-climb")
    v = J.judge(CAMPAIGN, led, "ch2-p3-climb", candidate={"geometry.sensor_altitude_m": 6000.0}, prediction="up")
    assert set(v["stars"]) == {"margin", "insight"} and v["thrift"] is None
