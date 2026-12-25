"""Judge: determinism, answers against the engine's numbers, requirement bounds, the validity gate, refusals."""
import dataclasses
import math

import numpy as np
import pytest
from scipy.integrate import quad

from irsense.radiometry import SIGMA, planck_nu
from irsense.wyrmsight import judge as J
from irsense.wyrmsight import model as M
from irsense.wyrmsight.ledger import Ledger
from irsense.wyrmsight.loader import load_campaign

P11 = "ch1-p1-heat-seen"
MW, LW = "Middle Glow 3–5 µm", "Far Glow 8–12 µm"


@pytest.fixture(scope="module")
def camp():
    return load_campaign()


def ref(lo, hi, T=305.0):
    return J.band_emission_fraction(lo, hi, T)


# ----------------------------------------------------------------------------- the engine number for 1.1
def test_band_fraction_matches_adaptive_quadrature():
    for lo, hi, T in ((3.0, 5.0, 305.0), (8.0, 12.0, 305.0), (3.4, 5.0, 900.0), (1.0, 2.5, 1200.0)):
        q = quad(lambda n: float(planck_nu(np.array([n]), T)[0]), 1e4 / hi, 1e4 / lo, limit=400, epsabs=0, epsrel=1e-12)[0]
        assert ref(lo, hi, T) == pytest.approx(q / (SIGMA * T ** 4 / math.pi), rel=1e-6)


def test_band_fraction_limits():
    assert ref(0.5, 2000.0) == pytest.approx(1.0, abs=2e-4)                 # the whole curve is σT⁴/π
    assert ref(3.0, 4.0) + ref(4.0, 5.0) == pytest.approx(ref(3.0, 5.0), rel=1e-6)   # additive in the band
    assert ref(8.0, 12.0, 400.0) != ref(8.0, 12.0, 305.0)


def test_ch1_p1_claims(camp):
    """The story's claims for 1.1, checked like guided-scenario claims: the 8–12 µm share is the larger one, and a
    305 K body peaks near 9.5 µm (the misconception text and the brief say so)."""
    mw, lw = ref(3.0, 5.0), ref(8.0, 12.0)
    assert lw > mw
    assert 9.0 < 2897.77 / 305.0 < 10.0
    lam = np.linspace(2.0, 30.0, 28001)
    B_lam = planck_nu(1e4 / lam, 305.0) * 1e4 / lam ** 2                     # per µm
    assert 9.4 < lam[np.argmax(B_lam)] < 9.6
    p = camp.puzzles[P11]
    assert p.predict.resolve == {"kind": "largest_answer", "map": {MW: "mwir-share", LW: "lwir-share"}}
    assert [m.when for m in p.debrief.misconceptions] == [MW]


# ----------------------------------------------------------------------------- 1.1 verdicts
def j11(camp, mw, lw, prediction=LW, hints=0):
    return J.judge(camp, Ledger(), P11, answers={"mwir-share": mw, "lwir-share": lw}, prediction=prediction, hints_used=hints)


def test_good_estimate_passes_and_reveals_the_working(camp):
    v = j11(camp, 0.015, 0.25)
    assert v["passed"] and v["validity_gate"] == [] and v["requirements"] == []
    assert [a["reference"] for a in v["answers"]] == [ref(3, 5), ref(8, 12)]
    assert all(a["working"]["steps"] for a in v["answers"])
    assert v["prediction"] == {"kind": "choice", "value": LW, "correct": True, "answer": LW, "reason": None}
    assert v["stars"] == {"margin": 0, "insight": 3} and v["debrief"]["misconceptions"] == []
    assert v["entry"]["design"] == {} and v["entry"]["result"]["passed"]


def test_tolerance_edges(camp):
    mw, lw = ref(3, 5), ref(8, 12)
    assert j11(camp, mw * 1.249, lw * 0.751)["passed"]
    v = j11(camp, mw * 1.26, lw)
    assert not v["passed"] and v["answers"][0]["off"] == "high" and v["answers"][1]["passed"]
    assert j11(camp, mw, lw * 0.74)["answers"][1]["off"] == "low"


def test_failed_estimate_hides_the_engine_number(camp):
    v = j11(camp, 0.30, 0.02, prediction=MW)
    assert not v["passed"]
    assert all(a["reference"] is None and a["working"] is None for a in v["answers"])
    assert [a["off"] for a in v["answers"]] == ["high", "low"]
    assert v["stars"] == {"margin": 0, "insight": 0}


def test_asking_for_the_working_after_a_miss(camp):
    """Principle 7 with PLAN.md W28: a miss shows the working on request, charged as the whole hint ladder."""
    n = len(camp.puzzles[P11].hints)
    assert n == 4
    with pytest.raises(J.JudgeError, match="whole hint ladder"):
        J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.3, "lwir-share": 0.02}, prediction=MW, hints_used=1,
                show_working=True)
    v = J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.3, "lwir-share": 0.02}, prediction=MW, hints_used=n,
                show_working=True)
    assert not v["passed"] and [a["reference"] for a in v["answers"]] == [ref(3, 5), ref(8, 12)]
    steps = v["answers"][0]["working"]["steps"]
    assert any("Adding the one-micron slices" in x for x in steps)       # the table method, with this problem's numbers
    # passing afterwards earns no no-hints star
    v = J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.015, "lwir-share": 0.25}, prediction=LW, hints_used=n,
                show_working=True)
    assert v["passed"] and v["stars"]["insight"] == 3        # Chapter 1 is a learning chapter: the working is free (UX item 4, W48)


def test_wrong_prediction_gets_the_misconception(camp):
    v = j11(camp, 0.015, 0.25, prediction=MW, hints=2)
    assert v["passed"] and v["prediction"]["correct"] is False and v["prediction"]["answer"] == LW
    assert [m["id"] for m in v["debrief"]["misconceptions"]] == ["hot-means-short"]
    assert v["stars"]["insight"] == 2        # a wrong prediction still misses its star; hints are free in Chapter 1 (W48)


def test_misconception_waits_for_the_estimate(camp):
    # the misconception names the right glow-colour (and the 9.5 um peak), so a missed estimate does not show it (W64)
    v = j11(camp, 0.015, 0.10, prediction=MW)
    assert not v["passed"] and v["prediction"]["correct"] is False and v["prediction"]["answer"] is None
    assert v["debrief"]["misconceptions"] == []
    v = J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.015, "lwir-share": 0.10}, prediction=MW, hints_used=4, show_working=True)
    assert [m["id"] for m in v["debrief"]["misconceptions"]] == ["hot-means-short"]      # asking for the working shows it


def test_ch3_p1_claims(camp):
    """3.1's misconception and its slow-glass note: the old F/12 glass makes a Middle Glow spot about eight crystal grains
    wide, and only glass near F/1 brings it inside one grain (W65)."""
    from irsense.wyrmsight.formulas import airy_diameter_um
    p = camp.puzzles["ch3-p1-blur"]
    rows = {r["key"]: r["value"] for r in p.method.args["rows"]}
    f_number = rows["optics.focal_length_m"] / rows["optics.aperture_diameter_m"]
    lam = (rows["band.lambda_min_um"] + rows["band.lambda_max_um"]) / 2
    pitch = rows["detector.pitch_um"]
    assert f_number == pytest.approx(12.0) and lam == pytest.approx(4.2)
    assert round(airy_diameter_um(lam, f_number) / pitch) == 8                               # "about eight crystal grains"
    assert airy_diameter_um(rows["band.lambda_max_um"], 1.0) < pitch < airy_diameter_um(lam, 1.5)   # "near F/1"
    assert [m.when for m in p.debrief.misconceptions] == ["smaller"]


def test_ch3_p1_misconception_on_a_held_estimate(camp):
    # a wrong "smaller" with a held estimate gets the misconception; a missed estimate or a right prediction does not
    def j(spot, prediction):
        return J.judge(camp, Ledger(), "ch3-p1-blur", answers={"spot": spot}, prediction=prediction, hints_used=0)
    v = j(123.0, "smaller")
    assert v["passed"] and v["prediction"]["correct"] is False
    assert [m["id"] for m in v["debrief"]["misconceptions"]] == ["wavelength-is-the-spot"]
    assert j(40.0, "smaller")["debrief"]["misconceptions"] == []
    assert j(123.0, "bigger")["debrief"]["misconceptions"] == []


def test_missing_answer_fails(camp):
    v = J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.015}, prediction=LW)
    assert not v["passed"] and v["answers"][1]["given"] is None


def test_verdicts_are_deterministic(camp):
    assert j11(camp, 0.015, 0.25) == j11(camp, 0.015, 0.25)
    assert j11(camp, 0.015, 0.25)["provenance"]["config_hash"] == j11(camp, 0.02, 0.3)["provenance"]["config_hash"]


@pytest.mark.parametrize("kw,msg", [
    (dict(prediction=None), "prediction is required"),
    (dict(prediction="Near Glow"), "not one of"),
    (dict(candidate={"band": "LWIR"}), "not unlocked"),
    (dict(answers={"mwir-share": "lots"}), "finite number"),
    (dict(answers={"mwir-share": float("nan")}), "finite number"),
    (dict(answers={"swir-share": 0.1}), "unknown answer ids"),
    (dict(hints_used=-1), "hints_used"),
])
def test_refusals(camp, kw, msg):
    args = dict(answers={"mwir-share": 0.015, "lwir-share": 0.25}, prediction=LW)
    args.update(kw)
    with pytest.raises(J.JudgeError, match=msg):
        J.judge(camp, Ledger(), P11, **args)


def test_placeholders_are_never_graded(camp):
    c = _with_numbers(camp, "ch1-p2-brightest", M.PLACEHOLDER)
    with pytest.raises(J.JudgeError, match="still PLACEHOLDER"):
        J.judge(c, Ledger(), "ch1-p2-brightest", candidate={"band": "LWIR"}, prediction="LWIR")
    with pytest.raises(J.JudgeError, match="unknown puzzle"):
        J.judge(camp, Ledger(), "ch9", prediction="x")


# ----------------------------------------------------------------------------- requirement bounds
@pytest.mark.parametrize("status,value,op,req,holds", [
    ("within", 30.0, ">=", 25.0, True), ("within", 20.0, ">=", 25.0, False),
    ("beyond", 30.0, ">=", 25.0, True),       # a lower bound proves ">="
    ("beyond", 20.0, ">=", 25.0, False),      # ... but cannot prove more than it says
    ("beyond", 20.0, "<=", 25.0, False),      # and never proves "<="
    ("never", None, ">=", 5.0, False),        # never fails a reach requirement
    ("never", None, "<=", 25.0, True),        # Pd < 0.9 already at 10 km: the range is below 10 km
])
def test_range_status_bounds(status, value, op, req, holds):
    step = {"ranges_km": [10.0, 200.0]}
    iv = J._interval("range_pd90_km", dict(status=status, value_km=value), step)
    assert J._holds(op, iv, req) is holds


def test_margin_ratio_and_stars():
    assert J._ratio(">=", (30.0, 30.0), 25.0) == pytest.approx(1.2)
    assert J._ratio("<=", (20.0, 20.0), 25.0) == pytest.approx(1.25)
    assert J.margin_stars((1.1, 1.3, 1.6), 1.2) == 1 and J.margin_stars((1.1, 1.3, 1.6), 1.7) == 3
    assert J.margin_stars(None, 2.0) == 0 and J.insight_stars(None, 0) == 2


def _with_numbers(camp, pid, value, **steps_ov):
    """A copy of the campaign whose puzzle has a test requirement value (not content: content values come from freeze)."""
    p = camp.puzzles[pid]
    reqs = tuple(dataclasses.replace(r, value=value) for r in p.requirement)
    p2 = dataclasses.replace(p, requirement=reqs, stars=M.Stars(margin=(1.1, 1.3, 1.6)), **steps_ov)
    return dataclasses.replace(camp, puzzles={**camp.puzzles, pid: p2})


def test_requirement_verdict_and_validity_gate(camp):
    """Engine-backed requirement on an IRST step. A level path at 8 km swept to 200 km is outside the validated
    envelope (level path; longest validated path 194.8 km), so the gate fails it even when the range is met
    (PLAN.md W22); the puzzle's own geometry (setting aerie-patrol) is inside it and passes."""
    pid = "ch2-p1-thirsty"
    outside = M.Step(label="Steaming South", uses=(), overrides={**camp.puzzles[pid].steps[0].overrides,
                     "geometry": {"sensor_altitude_m": 8000.0, "source_altitude_m": 8000.0, "range_stop_km": 200.0}})
    c = _with_numbers(camp, pid, 1.0, steps=(outside,))
    v = J.judge(c, Ledger(), pid, candidate={"band": "MWIR"}, prediction="MWIR")
    assert all(r["passed"] for r in v["requirements"]) and v["validity_gate"] and not v["passed"]
    c = _with_numbers(camp, pid, 1.0)
    v = J.judge(c, Ledger(), pid, candidate={"band": "MWIR"}, prediction="MWIR")
    assert v["validity_gate"] == [], v["validity_gate"]
    r = v["requirements"][0]
    assert v["passed"] and r["passed"] and v["margin"] == pytest.approx(r["ratio"])
    rng = v["steps"]["Steaming South"]["range_pd90_km"]
    assert r["ratio"] == pytest.approx(rng["value_km"] / 1.0)
    assert v["stars"]["margin"] == 3
    v2 = J.judge(c, Ledger(), pid, candidate={"band": "MWIR"}, prediction="MWIR")
    assert v2 == v                                                     # deterministic with the engine in the loop
    high = _with_numbers(camp, pid, 1e4)
    assert not J.judge(high, Ledger(), pid, candidate={"band": "MWIR"}, prediction="MWIR")["passed"]


def test_crossover_window_answers(camp):
    """1.3: an interval passes when it holds an engine crossover hour (give or take the tolerance) and is at most
    WINDOW_MAX_H wide; both the morning and the evening crossing make their nearest prediction right."""
    from irsense import engine
    from irsense.wyrmsight.loader import page_config
    p = camp.puzzles["ch1-p3-roosting"]
    hours = sorted(engine.diurnal(page_config("imager", p.base))["crossover_hours"])
    assert len(hours) == 2 and hours[0] < 12 < hours[1]
    def j(ans, pred="dusk"):
        return J.judge(camp, Ledger(), p.id, answers={"hardest-hours": ans}, prediction=pred)
    v = j([hours[1] - 1.0, hours[1] + 1.0])
    assert v["passed"] and v["answers"][0]["reference"] == hours and v["prediction"]["correct"] is True
    assert j([hours[0] - 0.4 - 1.0, hours[0] - 0.4], "dawn")["passed"]          # within the half-hour tolerance
    assert not j([hours[0] - 0.6 - 1.0, hours[0] - 0.6])["passed"]
    assert not j([0.0, 24.0])["passed"]                                       # too wide to count
    w = j([11.0, 13.0], "midday")
    assert not w["passed"] and w["prediction"]["correct"] is False and w["answers"][0]["off"] in ("high", "low")
    with pytest.raises(J.JudgeError, match="start hour"):
        j([20.0, 18.0])


def test_debrief_attribution_runs(camp):
    a = J.attribution(camp, Ledger(), "ch2-p3-climb", {"geometry.sensor_altitude_m": 4000.0})
    assert a["separable"] and any(s["changed"] for s in a["stages"])
    assert J.attribution(camp, Ledger(), P11)["separable"] is False


def test_ch1_crossover_lesson_claims(camp):
    """The crossover lesson's claims (task 10 story pass), checked against the engine's thermal model on 1.3's roost:
    the scales swing further than the rock, are warmer at noon and colder at midnight, and the two cross twice."""
    import numpy as np
    from irsense import engine
    from irsense.wyrmsight.judge import puzzle_config
    from irsense.wyrmsight.loader import page_config
    cfg = page_config("imager", puzzle_config(camp, Ledger(), camp.puzzles["ch1-p3-roosting"], {}))
    d = engine.diurnal(cfg)
    tg, bg, h = np.asarray(d["T_tg_K"]), np.asarray(d["T_bg_K"]), np.asarray(d["hours"])
    assert np.ptp(tg) > np.ptp(bg)
    noon, midnight = np.argmin(abs(h - 12.0)), np.argmin(abs(h - 0.0))
    assert tg[noon] > bg[noon] and tg[midnight] < bg[midnight]
    assert len(d["crossover_hours"]) == 2


# ----------------------------------------------------------------------------- UX item 2: reasons and predict: none
def test_ch1_reason_claims(camp):
    """The Chapter 1 reason notes' claims, checked against the engine (UX item 2)."""
    from irsense import engine
    from irsense.wyrmsight import formulas as F
    from irsense.wyrmsight.judge import puzzle_config
    from irsense.wyrmsight.loader import page_config
    # 1.1: the peak and the largest slice lie in 8-12 µm; every Far Glow slice beats the whole Middle Glow
    sl = F.emission_slices(305.0, 1.0, 20.0, 1.0)
    top = max(sl, key=lambda r: r["fraction"])
    assert 8.0 <= top["lo_um"] < 12.0 and 8.0 < 2897.77 / 305.0 < 12.0
    assert min(r["fraction"] for r in sl if 8 <= r["lo_um"] < 12) > ref(3.0, 5.0)
    # 1.2: LWIR's signal is larger up close, MWIR's falls away more slowly and reaches further
    pv = {b: J.preview(camp, Ledger(), "ch1-p2-brightest", candidate={"band": b})["steps"]["noon"] for b in ("MWIR", "LWIR")}
    assert pv["LWIR"]["snr"][0] > pv["MWIR"]["snr"][0]
    assert pv["MWIR"]["snr"][-1] > pv["LWIR"]["snr"][-1]
    assert pv["MWIR"]["snr"][-1] / pv["MWIR"]["snr"][0] > pv["LWIR"]["snr"][-1] / pv["LWIR"]["snr"][0]
    assert pv["MWIR"]["range_pd90_km"]["value_km"] > pv["LWIR"]["range_pd90_km"]["value_km"]
    # 1.3: two crossings, one warming and one cooling; several degrees apart at midnight; the drake far warmer at noon
    d = engine.diurnal(page_config("imager", puzzle_config(camp, Ledger(), camp.puzzles["ch1-p3-roosting"], {})))
    tg, bg, h = np.asarray(d["T_tg_K"]), np.asarray(d["T_bg_K"]), np.asarray(d["hours"])
    c1, c2 = sorted(d["crossover_hours"])
    assert 3 < c1 < 10 and 15 < c2 < 21
    assert abs(tg - bg)[np.argmin(abs(h - 0.0))] > 3.0
    assert (tg - bg)[np.argmin(abs(h - 12.0))] > 10.0
    # the Proving: at dusk drake and ground are within a degree; the noon winner (MWIR) fails; LWIR keeps several
    # times MWIR's signal over the first half of the ranges
    dv = {b: J.preview(camp, Ledger(), "ch1-proving", candidate={"band": b})["steps"]["dusk"] for b in ("MWIR", "LWIR")}
    dd = dv["LWIR"]["diurnal"]
    i = int(np.argmin(abs(np.asarray(dd["hours"]) - 19.3)))
    assert abs(dd["target_k"][i] - dd["background_k"][i]) < 1.0
    assert not J.judge(camp, Ledger(), "ch1-proving", candidate={"band": "MWIR"}, prediction="MWIR")["passed"]
    half = len(dv["LWIR"]["snr"]) // 2
    assert all(abs(lw) > 3 * abs(mw) for lw, mw in zip(dv["LWIR"]["snr"][:half], dv["MWIR"]["snr"][:half]))


def test_every_ch1_prediction_offers_reasons(camp):
    for p in camp.puzzles.values():
        if p.chapter == 1 and p.graded:
            assert 2 <= len(p.predict.reasons) <= 4, p.id


def test_reason_kept_and_note_waits_for_the_estimate(camp):
    miss = J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.2, "lwir-share": 0.05}, prediction=MW,
                   reason={"id": "heat-is-short", "text": "  forges look orange  "})
    r = miss["prediction"]["reason"]
    assert r["id"] == "heat-is-short" and r["own"] == "forges look orange" and r["text"].startswith("Heat-light")
    assert r["note"] is None                                    # no hint at the answer before the estimate holds
    ok = J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.015, "lwir-share": 0.25}, prediction=MW,
                 reason={"id": "heat-is-short"})
    assert "forge" in ok["prediction"]["reason"]["note"]
    assert ok["entry"]["prediction"]["reason"] == {"id": "heat-is-short"}
    assert ok["stars"] == J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.015, "lwir-share": 0.25},
                                  prediction=MW)["stars"]     # a reason never changes the grade
    for bad in ({"id": "nope"}, {"text": 5}, {"text": "x" * 201}, {"why": "x"}, "because"):
        with pytest.raises(J.JudgeError):
            J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.015, "lwir-share": 0.25}, prediction=LW, reason=bad)


def test_predict_none_takes_no_prediction(camp):
    fog = camp.puzzles["ch2-p2-fog"] if "ch2-p2-fog" in camp.puzzles else next(p for p in camp.puzzles.values() if p.title == "Valley Fog")
    assert fog.predict.kind == "none" and fog.predict.reasons == ()
    with pytest.raises(J.JudgeError, match="takes no prediction"):
        J._check_prediction(fog, 50.0)
    J._check_prediction(fog, None)
    with pytest.raises(J.JudgeError, match="no reason"):
        J._check_reason(fog, {"text": "x"})


# ----------------------------------------------------------------------------- UX item 4: never penalise learning
@pytest.mark.parametrize("mw, lw, which, text", [
    (0.0024, 0.2672, "mwir-share", "3–4 µm row only"),
    (0.0024 + 0.0119 + 0.0286, 0.2672, "mwir-share", "3–6 µm rows added up"),
    (0.000143, 0.2672, "mwir-share", "as a fraction"),
    (0.0143, 0.0669, "lwir-share", "8–9 µm row only"),
    (0.0143, 0.0669 + 0.0691, "lwir-share", "8–10 µm rows added up"),
    (0.0143, 0.0143, "lwir-share", "other band (3 to 5 µm)"),
    (0.0143, 0.002672, "lwir-share", "as a fraction"),
    (0.0143, 0.50, "lwir-share", "Check which rows you added"),
])
def test_ch1_p1_feedback_names_the_slip(camp, mw, lw, which, text):
    """The common 1.1 slips are named from the slice table, without giving the right number."""
    v = j11(camp, mw, lw)
    a = next(x for x in v["answers"] if x["id"] == which)
    assert not a["passed"] and text in a["slip"]
    other = next(x for x in v["answers"] if x["id"] != which)
    assert other["passed"] and other["slip"] is None
    assert a["reference"] is None and "26.7" not in a["slip"] and "1.43" not in a["slip"]


def test_learning_chapters_charge_no_stars_for_hints_or_working(camp):
    p = camp.puzzles[P11]
    assert J.is_learning(camp, p) and not J.is_learning(camp, camp.puzzles["ch2-p1-thirsty"])
    free = J.judge(camp, Ledger(), P11, answers={"mwir-share": 0.0143, "lwir-share": 0.2672}, prediction=LW,
                   hints_used=len(p.hints), show_working=True)
    assert free["passed"] and free["stars"]["insight"] == 3 and free["learning"] is True
    assert J.insight_stars(True, 2, learning=False) == 2 and J.insight_stars(True, 2, learning=True) == 3


def test_stars_rule_is_noted_once_before_it_first_applies(camp):
    notes = {pid: J.stars_note(camp, camp.puzzles[pid]) for pid in camp.puzzle_order()}
    shown = {k: v for k, v in notes.items() if v}
    assert list(shown) == [P11, "ch2-p1-thirsty"]
    assert "free" in shown[P11] and "hints count" in shown["ch2-p1-thirsty"]


# ----------------------------------------------------------------------------- Chapter 2 (PLAN.md W51-W52)
def test_ch2_predictions_are_decided_by_the_engine(camp):
    """2.1 (best glow-colour in the Steaming South, where the design is judged), 2.3 (which way the reach moves as the patrol climbs) and the Second
    Proving (does your design hold) are resolved by engine runs."""
    from irsense.wyrmsight.solve import reference_ledger
    led = reference_ledger(camp, "ch2-p1-thirsty")
    v = J.judge(camp, led, "ch2-p1-thirsty", candidate={"band": "MWIR"}, prediction="MWIR")
    assert v["passed"] and v["prediction"]["correct"] is True and v["prediction"]["answer"] == "MWIR"
    v = J.judge(camp, led, "ch2-p1-thirsty", candidate={"band": "MWIR"}, prediction="LWIR")
    assert v["passed"] and v["prediction"]["correct"] is False
    v = J.judge(camp, led, "ch2-p1-thirsty", candidate={"band": "LWIR"}, prediction="MWIR")
    assert not v["passed"] and v["prediction"]["correct"] is True      # a design puzzle has no estimate to hide it behind
    led = reference_ledger(camp, "ch2-p3-climb")
    v = J.judge(camp, led, "ch2-p3-climb", candidate={"geometry.sensor_altitude_m": 6000.0}, prediction="up")
    assert v["passed"] and v["prediction"]["correct"] is True and v["stars"]["insight"] == 3
    led = reference_ledger(camp, "ch2-proving")
    v = J.judge(camp, led, "ch2-proving", prediction="no")
    assert v["passed"] and v["prediction"]["correct"] is False and v["prediction"]["answer"] == "yes"


def test_ch2_reason_claims(camp):
    """The Chapter 2 reason notes' numbers and mechanisms, checked against the engine."""
    from irsense.irst_attribution import attribute
    from irsense.wyrmsight.judge import puzzle_config
    from irsense.wyrmsight.loader import page_config
    from irsense.wyrmsight.solve import reference_ledger
    led = reference_ledger(camp, "ch2-p1-thirsty")
    pv = {b: J.preview(camp, led, "ch2-p1-thirsty", candidate={"band": b})["steps"] for b in ("MWIR", "LWIR")}
    r = lambda b, s: pv[b][s]["range_pd90_km"]                                    # noqa: E731
    assert f"{r('MWIR', 'Steaming South')['value_km']:.1f}" == "24.6" and f"{r('LWIR', 'Steaming South')['value_km']:.1f}" == "12.4"
    assert f"{r('LWIR', 'Frostmarch')['value_km']:.1f}" == "47.8"
    assert r("MWIR", "Frostmarch")["status"] == "beyond" and r("MWIR", "Frostmarch")["value_km"] == pytest.approx(55.0)
    # "about a quarter of its reach", and the Middle Glow keeps a larger share: its Frostmarch reach on a longer sweep
    from irsense import irst
    from irsense.guided import merge
    p1 = camp.puzzles["ch2-p1-thirsty"]
    fm = merge(next(s for s in p1.steps if s.label == "Frostmarch").overrides, {"geometry": {"range_start_km": 12.0, "range_stop_km": 120.0}})
    far = irst.evaluate(page_config("irst", merge(puzzle_config(camp, led, p1, {"band": "MWIR"}), fm)))["headline"]["r90"]
    kept = {"LWIR": r("LWIR", "Steaming South")["value_km"] / r("LWIR", "Frostmarch")["value_km"],
            "MWIR": r("MWIR", "Steaming South")["value_km"] / far["value_km"]}
    assert far["status"] == "within" and 0.23 < kept["LWIR"] < 0.28 and kept["MWIR"] > 1.3 * kept["LWIR"]
    sa = J.step_attribution(camp, led, "ch2-p1-thirsty", {"band": "LWIR"})["comparisons"][0]["stages"]
    assert max(sa, key=lambda s: abs(s["effect"]))["stage"] == "transmission"             # "most of the gain is sky-drink"
    led = reference_ledger(camp, "ch2-p3-climb")
    p = camp.puzzles["ch2-p3-climb"]
    reach = {a: J.preview(camp, led, p.id, candidate={"geometry.sensor_altitude_m": a})["steps"]["humid haze"]["range_pd90_km"]["value_km"]
             for a in (3000.0, 12000.0)}
    assert f"{reach[3000.0]:.1f}" == "23.2" and f"{reach[12000.0]:.1f}" == "35.4"
    cfg = lambda a: page_config("irst", puzzle_config(camp, led, p, {"geometry.sensor_altitude_m": a}))   # noqa: E731
    st = attribute(cfg(3000.0), cfg(12000.0))["stages"]
    assert max(st, key=lambda s: abs(s["effect"]))["stage"] == "transmission"
    # the Proving: the Steaming South is the harder sky for the reference design
    v = J.judge(camp, reference_ledger(camp, "ch2-proving"), "ch2-proving", prediction="yes")
    assert v["steps"]["Frostmarch"]["range_pd90_km"]["value_km"] > v["steps"]["Steaming South"]["range_pd90_km"]["value_km"]


def test_ch2_climb_path_claims(camp):
    """2.3's lesson, reason notes and debrief picture, checked against how the engine models the air (PLAN.md W63):
    the haze and water vapour thin steadily with height and have no top; at the same sight-line length, a line from
    the highest patrol crosses less wet, hazy air and spends less of its length in the thickest air near the ground
    than one from the lowest; a longer line from the same height crosses more, not less."""
    from irsense import engine, propagation as pp
    from irsense.atmosphere import depression_for_range, make_path
    from irsense.irst import to_imager_config
    from irsense.wyrmsight.judge import puzzle_config
    from irsense.wyrmsight.loader import page_config
    from irsense.wyrmsight.solve import reference_ledger
    led = reference_ledger(camp, "ch2-p3-climb")
    p = camp.puzzles["ch2-p3-climb"]
    lo, hi = p.unlocked[0].min, p.unlocked[0].max

    def air(alt_m):
        ic = page_config("irst", puzzle_config(camp, led, p, {"geometry.sensor_altitude_m": alt_m}))
        atmos, _ = engine.atmos_stage(to_imager_config(ic))
        return ic, atmos

    ic, atmos = air(lo)
    z = np.linspace(0.0, hi / 1000.0, 121)
    water = atmos.profile.at(z)[2]
    haze = pp.hydrometeor_extinction(atmos.hydro, z, np.array([4.0]))[0][:, 0]
    for prof in (water, haze):
        assert np.all(np.diff(prof) < 0)                                  # thins with every step up
        assert np.all(prof > 0)                                           # and never stops: no top to climb out of
        assert prof[z <= 2.0].mean() > 5 * prof[z >= 3.0].mean()          # thickest near the ground

    target_km = ic.geometry.source_altitude_m / 1000.0
    thick_km = 1.7                                                         # "near the ground": the lowest 1.7 km

    def along(alt_m, range_km):
        _, a = air(alt_m)
        h = alt_m / 1000.0
        g = make_path(h, float(depression_for_range(h, target_km, range_km)), range_km)
        zm, ds = 0.5 * (g.z_km[1:] + g.z_km[:-1]), np.diff(g.s_km)
        ext = pp.hydrometeor_extinction(a.hydro, zm, np.array([4.0]))[0][:, 0]
        return dict(water=float(np.sum(a.profile.at(zm)[2] * ds)), haze=float(np.sum(ext * ds)),
                    thick=float(np.sum(ds[zm < thick_km]) / range_km))

    rng = 30.0
    low, high = along(lo, rng), along(hi, rng)
    assert high["water"] < low["water"] and high["haze"] < low["haze"]    # same length, less wet air from higher up
    assert high["thick"] < 0.5 * low["thick"]                             # only the stretch near the drake is in it
    longer = along(lo, 40.0)
    assert longer["water"] > low["water"] and longer["haze"] > low["haze"]    # longer from the same height: more air
    assert longer["thick"] * 40.0 > low["thick"] * rng                        # and more length in the thick air
    assert [r.id for r in p.predict.reasons] == ["less-in-the-wet", "longer-path", "same-drake"]


def test_every_graded_prediction_offers_reasons(camp):
    for p in camp.puzzles.values():
        if p.graded and p.predict.kind != "none":
            assert 2 <= len(p.predict.reasons) <= 4, p.id
            assert p.predict.resolve is not None, p.id


def test_valley_fog_shows_its_working(camp):
    from irsense.wyrmsight.solve import reference_ledger
    v = J.judge(camp, reference_ledger(camp, "ch2-p2-fog"), "ch2-p2-fog", answers={"surviving-share": 0.19})
    w = v["answers"][0]["working"]
    assert v["passed"] and len(w["steps"]) == 3 and "28.0 km" in w["steps"][0] and "4.9 km" in w["steps"][1]
    assert "pd" not in v["steps"]["fog"]                                          # curves stay out of the verdict
    p = J.preview(camp, reference_ledger(camp, "ch2-p2-fog"), "ch2-p2-fog")
    assert len(p["steps"]["fog"]["pd"]) == len(p["steps"]["fog"]["ranges_km"])


def test_background_fill_requirement_fails_an_overflowing_cup(camp):
    """Chapter 4 (C4-1): the IRST page reports how full the background alone leaves the crystal cup, and a requirement
    on ``background_fill_max`` fails a design whose cup overflows, whatever its range (the engine does not clip)."""
    pid = "ch2-p1-thirsty"
    p = camp.puzzles[pid]
    s0 = p.steps[0]

    def run(detector):
        step = M.Step(label=s0.label, uses=s0.uses, overrides={**s0.overrides, "detector": detector})
        req = M.Requirement(metric="background_fill_max", op="<=", value=1.0, args={}, steps=())
        c = dataclasses.replace(camp, puzzles={**camp.puzzles, pid: dataclasses.replace(
            p, steps=(step,), requirement=(req,), stars=M.Stars(margin=(1.1, 1.3, 1.6)))})
        return J.judge(c, Ledger(), pid, candidate={"band": "MWIR"}, prediction="MWIR")

    ok = run({"integration_time_ms": 2.0})
    fill = ok["steps"][s0.label]["background_fill_max"]
    assert 0.0 < fill < 1.0 and ok["passed"]
    assert ok["requirements"][0]["ratio"] == pytest.approx(1.0 / fill)
    full = run({"integration_time_ms": 2.0, "full_well_e": 0.5 * fill * 1.0e7})   # a cup half the charge collected
    assert full["steps"][s0.label]["background_fill_max"] == pytest.approx(2.0, rel=1e-9)
    assert not full["passed"] and not full["requirements"][0]["passed"]


def test_background_fill_is_an_irst_metric_only():
    assert M.METRICS["background_fill_max"]["pages"] == ("irst",)
    assert "background_fill_max" in M.REQUIREMENT_METRICS
