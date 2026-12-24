"""Chapter 4 (PLAN.md C4-5): every number the content states is the simulator's, and the game-layer pieces it needs
(the mount, the crystal family, the spec sheet's engine rows, fixed extra requirements) behave."""
import numpy as np
import pytest

from irsense import irst
from irsense.bands import BAND_PRESETS
from irsense.guided import merge
from irsense.wyrmsight import judge as J
from irsense.wyrmsight import requests as R
from irsense.wyrmsight.loader import PRESETS, load_campaign, page_config
from irsense.wyrmsight.solve import reference_ledger


@pytest.fixture(scope="module")
def camp():
    return load_campaign()


def _cfg(camp, pid, candidate=None, step=None):
    p = camp.puzzles[pid]
    ov = J.puzzle_config(camp, reference_ledger(camp, pid), p, candidate or {})
    return J.step_config(camp, p, ov, step.overrides if step else {})


def test_the_cup_sheet_is_the_simulators(camp):
    """4.1's sheet: the cup and the longest drinking time are the design's, and the noon charge is the engine's."""
    p = camp.puzzles["ch4-p1-cup"]
    cfg = _cfg(camp, p.id)
    rows = {r.get("key") or r["output"]: r["value"] for r in p.method.args["rows"]}
    assert cfg.detector.full_well_e == rows["detector.full_well_e"]
    assert cfg.detector.max_integration_ms == rows["detector.max_integration_ms"]
    r = irst.evaluate(cfg)
    e_per_ms = float(np.nanmax(r["well_fill_bg"])) * cfg.detector.full_well_e / r["t_int_ms"][0]
    assert rows["background_e_per_ms"] == pytest.approx(e_per_ms, rel=1e-3)
    a = p.answer[0].args
    assert a == {"full_well_e": rows["detector.full_well_e"], "e_per_ms": rows["background_e_per_ms"]}
    fill = a["full_well_e"] / a["e_per_ms"]
    assert 24.5 < fill < 25.5                                    # "about 25 ms"
    assert 2.3 < fill / rows["detector.max_integration_ms"] < 2.7    # "about two and a half times"


def test_the_far_glow_cup_fills_in_under_a_millisecond(camp):
    """4.1's misconception: the Far Glow crystal's cup fills in under a millisecond at the same noon."""
    lw = BAND_PRESETS["LWIR"]["overrides"]
    p = camp.puzzles["ch4-p1-cup"]
    ov = merge(J.puzzle_config(camp, reference_ledger(camp, p.id), p), merge(lw, {"detector": {"integration_time_ms": 0.5}}))
    cfg = page_config("irst", ov)
    r = irst.evaluate(cfg)
    assert 0.5 / float(np.nanmax(r["well_fill_bg"])) < 1.0


def test_the_scout_carries_only_the_warming_lattice(camp):
    """4.2: the cooled glass is over the scout drake's limit, the uncooled one fits; the cooled one sees more than
    three times as far in the Steaming South (the reasons' claim)."""
    p = camp.puzzles["ch4-p2-frost"]
    led = reference_ledger(camp, p.id)
    v = {c: J.judge(camp, led, p.id, candidate={"crystal": c}, prediction=c) for c in ("cooled", "uncooled")}
    assert v["cooled"]["carry"]["drake"] == "scout-drake" and not v["cooled"]["carry"]["passed"]
    assert v["uncooled"]["carry"]["passed"] and v["uncooled"]["passed"] and not v["cooled"]["passed"]
    ss = {c: v[c]["steps"]["Steaming South"]["range_pd90_km"]["value_km"] for c in v}
    assert ss["cooled"] > 3 * ss["uncooled"]
    assert "cooler" in v["cooled"]["swapc"]["parts"] and "cooler" not in v["uncooled"]["swapc"]["parts"]


def test_the_crystal_warmth_keeps_every_earlier_proving(camp):
    """4.3's comment: a crystal that meets 4.3's reach keeps every earlier Proving: the reference, and the warmest
    half kelvin that still passes."""
    from irsense.wyrmsight.solve import evaluate
    p = camp.puzzles["ch4-p3-cold"]
    led = reference_ledger(camp, p.id)
    need = p.requirement[0].value
    warmest = max(T for T in (89.0, 89.5, 90.0, 90.5, 91.0, 91.5, 92.0) if evaluate(camp, led, p, {"detector.temperature_k": T})["worst"] >= need)
    assert 89.0 <= warmest < 92.0
    for T in (85.0, 89.0, warmest):
        lk = led.lock(p, {"detector.temperature_k": T}, rationale="test", campaign=camp)
        assert R.check(camp, lk, "ch2-proving").passed, T
        assert R.check(camp, lk, "ch3-proving").passed
    assert p.test.reference_solution == {"detector.temperature_k": 89.0}


def test_reading_takes_most_of_the_frame(camp):
    """4.4's notes: a full frame takes about 8 ms of the 10 ms frame to read; drinking, then reading, leaves under 2 ms."""
    itr = irst.evaluate(_cfg(camp, "ch4-p4-readout", {"readout.mode": "itr"}))
    iwr = irst.evaluate(_cfg(camp, "ch4-p4-readout", {"readout.mode": "iwr"}))
    assert 7.5 < itr["readout"]["t_read_s"] * 1e3 < 8.5
    assert itr["t_int_ms"][0] < 2.0 and iwr["t_int_ms"][0] == pytest.approx(10.0)


def test_the_ember_wyrm_is_hunted_from_the_copper_drake(camp):
    p = camp.puzzles["ch4-p5-ember"]
    assert J.drake_of(p) == "copper-drake"
    cfg = _cfg(camp, p.id, {"band": "MWIR"})
    assert cfg.source.plume
    v = J.judge(camp, reference_ledger(camp, p.id), p.id, candidate={"band": "MWIR"}, prediction="MWIR")
    assert v["passed"] and v["carry"]["drake"] == "copper-drake"


def test_the_fourth_proving_holds_with_the_fuel_and_no_overflow(camp):
    p = camp.puzzles["ch4-proving"]
    v = J.judge(camp, reference_ledger(camp, p.id), p.id, prediction="yes")
    assert v["passed"] and v["swapc"]["patrol_h"] == 4.0
    assert v["carry"]["weight_kg"] == pytest.approx(5.42, abs=0.01)
    fills = [r for r in v["requirements"] if r["metric"] == "background_fill_max"]
    assert len(fills) == len(p.steps) and all(r["passed"] for r in fills)
    assert v["thrift"]["spend"] == pytest.approx(5.42 / 6.0, abs=0.01) and v["stars"]["thrift"] == 3


def test_the_cooled_crystal_is_the_middle_glow_preset():
    assert PRESETS["crystal"]["cooled"]["overrides"] == BAND_PRESETS["MWIR"]["overrides"]
    cfg = page_config("irst", PRESETS["crystal"]["uncooled"]["overrides"])
    assert cfg.detector.kind == "thermal" and cfg.band.lambda_min_um >= 7.0
