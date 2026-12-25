"""The change-request engine (requests.py): scripted firing, Proving re-runs, candidates, ranking, termination."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from irsense.guided import merge
from irsense.wyrmsight import ledger as L
from irsense.wyrmsight import model as M
from irsense.wyrmsight import requests as R
from irsense.wyrmsight.loader import load_campaign
from irsense.wyrmsight.solve import reference_ledger

LW, MW = {"band": "LWIR"}, {"band": "MWIR"}


@pytest.fixture(scope="module")
def camp():
    return load_campaign()


@pytest.fixture(scope="module")
def before_proving(camp):
    return reference_ledger(camp, "ch1-proving")


def lock_proving(camp, led, design):
    return led.lock(camp.puzzles["ch1-proving"], design, rationale="why", campaign=camp)


def ref_ledgers(camp):
    """Every graded puzzle locked at its reference solution, one prefix per lock: (puzzle, ledger)."""
    led = L.Ledger()
    for pid in camp.puzzle_order():
        p = camp.puzzles[pid]
        led = led.lock(p, dict(p.test.reference_solution or {}), rationale="ref", campaign=camp)
        yield pid, led


def test_added_steps_follow_the_ledger(camp, before_proving):
    assert R.fired(camp, before_proving) == [] and R.added_steps(camp, before_proving, "ch1-proving") == ()
    led = lock_proving(camp, before_proving, LW)
    assert [r.id for r in R.fired(camp, led)] == ["cr-steaming-south"]
    assert [s.label for s in R.added_steps(camp, led, "ch1-proving")] == ["Steaming South noon"]
    assert R.added_steps(camp, led, "ch2-proving") == ()


def test_reference_path_only_reports_the_redeploy_pass(camp):
    """Every reference ledger: nothing fails, so nothing reopens; the First Proving lock reports the scripted pass."""
    seen = {}
    for pid, led in ref_ledgers(camp):
        rs = R.after_lock(camp, led, pid)
        assert R.pending(rs) == [], pid
        seen[pid] = rs
    rs = seen["ch1-proving"]
    assert [r["id"] for r in rs] == ["cr-steaming-south"]
    r = rs[0]
    assert r["passed"] and r["kind"] == "scripted" and r["pass_text"] and r["reopens"] == []
    # the pass report explains the added step: humid air costs reach through transmission; the Weather-Scholar leads
    assert r["step"] == "Steaming South noon" and r["dominant_stage"] == "transmission"
    assert r["mentors"][0]["id"] == "weather-scholar"
    assert r["attribution"]["new"] < r["attribution"]["old"]
    assert all(not v for k, v in seen.items() if k not in ("ch1-proving", "ch3-p1-blur", "ch4-p2-frost"))
    # Night raids (W67) fires on 3.1 and reports a pass on both locked Provings
    rs = seen["ch3-p1-blur"]
    assert [(r["id"], r["proving"], r["passed"]) for r in rs] == [("cr-night-raids", "ch1-proving", True),
                                                                  ("cr-night-raids", "ch2-proving", True)]
    # the long patrols (C4-5) fire on 4.2 and re-weigh the one economy Proving locked so far: the fuel fits
    rs = seen["ch4-p2-frost"]
    assert [(r["id"], r["proving"], r["passed"]) for r in rs] == [("cr-long-patrol", "ch3-proving", True)]


def test_redeploy_with_the_wrong_glow_reopens_the_proving(camp, before_proving):
    """A save that holds MWIR at the First Proving (as an older content version could) fails at dusk; the request
    reopens the Proving, and the sweep finds a band that recovers it."""
    led = before_proving.lock(camp.puzzles["ch1-proving"], MW)        # skips the API pass check on purpose
    rs = R.after_lock(camp, led, "ch1-proving")
    r = rs[0]
    assert r["id"] == "cr-steaming-south" and not r["passed"]
    assert [f["step"] for f in r["failing"]] == ["dusk"]
    assert [c["puzzle"] for c in r["reopens"]] == ["ch1-proving"]
    assert r["reopens"][0]["best_passes"] and r["reopens"][0]["design"] == MW        # pre-filled with the old answer
    assert R.pending(rs) == [dict(id="cr-steaming-south", proving="ch1-proving", reopens=["ch1-proving"],
                                  offer_reference=None)]
    # the fix: re-lock LWIR under the request; the re-run passes and nothing fires again
    fixed = led.lock(camp.puzzles["ch1-proving"], LW, reopened_by="cr-steaming-south", campaign=camp)
    assert R.after_lock(camp, fixed, "ch1-proving") == []


def test_design_driven_request_ranks_candidates(camp):
    """Re-locking the patrol altitude low breaks the Second Proving: a design-driven request reopens the decisions
    that feed it, best recovery first. The First Proving (imager page) is not one of them (W35)."""
    led = reference_ledger(camp, "ch2-proving")
    p = camp.puzzles["ch2-proving"]
    led = led.lock(p, dict(p.test.reference_solution or {}), campaign=camp)
    assert R.candidates(camp, led, "ch2-proving", None) == ["ch2-p1-thirsty", "ch2-p3-climb"]
    low = led.lock(camp.puzzles["ch2-p3-climb"], {"geometry.sensor_altitude_m": 3000.0}, reopened_by="design:ch2-proving",
                   campaign=camp)
    rs = R.after_lock(camp, low, "ch2-p3-climb")
    assert [r["id"] for r in rs] == ["design:ch2-proving"]
    r = rs[0]
    assert r["kind"] == "design" and not r["passed"] and r["mentors"]
    assert [c["puzzle"] for c in r["reopens"]][0] == "ch2-p3-climb" and r["reopens"][0]["best_passes"]
    assert len(r["reopens"]) <= R.MAX_REOPENS
    margins = [c["best_margin"] for c in r["reopens"]]
    assert margins == sorted(margins, reverse=True)


def test_reopen_limit_per_proving(camp):
    led = reference_ledger(camp, "ch2-proving")
    p = camp.puzzles["ch2-proving"]
    led = led.lock(p, dict(p.test.reference_solution or {}), campaign=camp)
    climb = camp.puzzles["ch2-p3-climb"]
    for alt in (3000.0, 3500.0):
        led = led.lock(climb, {"geometry.sensor_altitude_m": alt}, reopened_by="design:ch2-proving", campaign=camp)
    assert R.reopen_count(camp, led, "ch2-p3-climb", "ch2-proving") == 2
    r = R.after_lock(camp, led, "ch2-p3-climb")[0]
    assert "ch2-p3-climb" in r["exhausted"] and "ch2-p3-climb" not in [c["puzzle"] for c in r["reopens"]]


def _fog_campaign(camp):
    """The redeploy request with a dense fog bank at dusk instead: no glow-colour holds the reach."""
    r0 = camp.requests["cr-steaming-south"]
    fog = M.Step(label="Fog bank", uses=(), overrides={"atmosphere": {"visibility_km": 1.0}, "site": {"local_hour": 19.3}})
    return replace(camp, requests={r0.id: replace(r0, add_steps=(M.AddSteps(proving="ch1-proving", steps=(fog,)),))})


def test_engine_terminates_when_nothing_recovers(camp, before_proving):
    """The player keeps re-locking what the requests reopen (here: the other band, then the reference); the engine
    stops reopening after the limits, offers the reference, and once that is in place waives the Proving."""
    c = _fog_campaign(camp)
    led = before_proving.lock(c.puzzles["ch1-proving"], LW)
    rs = R.after_lock(c, led, "ch1-proving")
    seen = []
    for _ in range(10):
        if not R.pending(rs):
            break
        r = rs[0]
        seen.append((r["id"], [x["puzzle"] for x in r["reopens"]], r["offer_reference"] is not None))
        if r["reopens"]:
            pid = r["reopens"][0]["puzzle"]
            cur = led.active_entry(pid).design["band"]
            design = {"band": "MWIR" if cur == "LWIR" else "LWIR"}
        else:
            pid, design = next(iter(r["offer_reference"]["designs"].items()))
        led = led.lock(c.puzzles[pid], design, reopened_by=r["id"])
        rs = R.after_lock(c, led, pid)
    else:
        pytest.fail(f"no termination: {seen}")
    assert rs and not rs[0]["passed"] and rs[0]["waived"] and rs[0]["reopens"] == []
    assert len(seen) <= 1 + 2 * R.MAX_REOPENS_PER_PROVING


def test_offer_reference_after_the_limit(camp, before_proving):
    c = _fog_campaign(camp)
    led = before_proving.lock(c.puzzles["ch1-proving"], LW)
    for d in (MW, MW):
        led = led.lock(c.puzzles["ch1-proving"], d, reopened_by="design:ch1-proving")
    r = R.after_lock(c, led, "ch1-proving")[0]
    assert r["reopens"] == [] and r["offer_reference"] == dict(designs={"ch1-proving": LW}, insight_cost=True)


def test_deterministic_and_memoized(camp, before_proving):
    led = lock_proving(camp, before_proving, LW)
    R._memo.clear()
    a = R.after_lock(camp, led, "ch1-proving")
    n = len(R._memo)
    b = R.after_lock(camp, led, "ch1-proving")
    assert a == b and len(R._memo) == n        # second run served from the memo


def test_design_request_ids_reopen_any_graded_decision(camp):
    assert L.may_reopen(camp, "design:ch2-proving", "ch1-p2-brightest")
    assert not L.may_reopen(camp, "design:ch1-p2-brightest", "ch1-p2-brightest")      # not a Proving
    assert not L.may_reopen(camp, "design:nope", "ch1-proving")
    assert not L.may_reopen(camp, "design:ch2-proving", "ch0-p2-peak")                # a guided step
    assert not L.may_reopen(camp, "cr-steaming-south", "ch1-p2-brightest")


# ----------------------------------------------------------------------------- the API
@pytest.fixture(scope="module")
def client():
    from irsense_server import create_app
    return TestClient(create_app())


def _save(camp, led, pending=()):
    s = L.new_save(camp)
    return L.save_to_dict(replace(s, ledger=led.entries, pending_requests=tuple(pending)))


def test_lock_first_proving_reports_the_redeploy(client, camp, before_proving):
    body = dict(save=_save(camp, before_proving), puzzle="ch1-proving", candidate=LW, prediction="LWIR",
                rationale="LWIR holds at dusk.")
    v = client.post("/api/wyrmsight/judge", json=body).json()
    assert [s for s in v["steps"]] == ["noon", "dusk"]                 # the request has not fired yet
    r = client.post("/api/wyrmsight/lock", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert [q["id"] for q in out["requests"]] == ["cr-steaming-south"] and out["requests"][0]["passed"]
    assert out["save"]["pending_requests"] == []
    assert out["save"]["position"] == {"chapter": 2, "puzzle": "ch2-p1-thirsty", "state": "brief"}
    # judging the First Proving now includes the Steaming South step
    body2 = dict(body, save=out["save"])
    assert list(client.post("/api/wyrmsight/judge", json=body2).json()["steps"]) == ["noon", "dusk", "Steaming South noon"]


def test_lock_refused_while_a_request_is_open(client, camp, before_proving):
    led = before_proving.lock(camp.puzzles["ch1-proving"], MW)
    pend = [dict(id="cr-steaming-south", proving="ch1-proving", reopens=["ch1-proving"], offer_reference=None)]
    save = _save(camp, led, pend)
    nxt = dict(save=save, puzzle="ch2-p1-thirsty", candidate=MW, prediction="MWIR", rationale="x")
    r = client.post("/api/wyrmsight/lock", json=nxt)
    assert r.status_code == 422 and "change request is open" in r.json()["detail"]
    wrong = dict(nxt, reopened_by="cr-steaming-south")
    r = client.post("/api/wyrmsight/lock", json=wrong)
    assert r.status_code == 422 and "reopens ch2-p2" not in r.json()["detail"] and "no open change request" in r.json()["detail"]
    fix = dict(save=save, puzzle="ch1-proving", candidate=LW, prediction="LWIR", rationale="Far Glow holds at dusk.",
               reopened_by="cr-steaming-solve")
    assert client.post("/api/wyrmsight/lock", json=fix).status_code == 422
    fix["reopened_by"] = "cr-steaming-south"
    r = client.post("/api/wyrmsight/lock", json=fix)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["requests"] == [] and out["save"]["pending_requests"] == []
    e = out["save"]["ledger"][-1]
    assert e["reopened_by"] == "cr-steaming-south" and e["supersedes"] is not None
    assert out["save"]["position"]["puzzle"] == "ch2-p1-thirsty"


def test_save_refuses_a_forged_pending_request(camp, before_proving):
    bad = _save(camp, before_proving, [dict(id="cr-steaming-south", reopens=["ch1-p2-brightest"])])
    with pytest.raises(L.LedgerError, match="cannot reopen"):
        L.save_from_dict(bad, camp)
    with pytest.raises(L.LedgerError, match="malformed"):
        L.save_from_dict(_save(camp, before_proving, ["x"]), camp)


# ----------------------------------------------------------------------------- Night raids begin (PLAN.md W67)
NIGHT = ["Frostmarch 03:00", "Frostmarch dusk", "Steaming South 03:00", "Steaming South dusk"]


def ledger_to(camp, upto, over=None):
    """Every puzzle locked at its reference solution (with ``over`` swapped in) up to and including ``upto``."""
    led = L.Ledger()
    for pid in camp.puzzle_order():
        p = camp.puzzles[pid]
        led = led.lock(p, {**(p.test.reference_solution or {}), **(over or {}).get(pid, {})}, rationale="ref", campaign=camp)
        if pid == upto:
            return led


def test_night_raids_add_the_small_hours_and_dusk_to_every_proving(camp):
    before = ledger_to(camp, "ch2-proving")
    assert "cr-night-raids" not in [r.id for r in R.fired(camp, before)]
    led = ledger_to(camp, "ch3-p1-blur")              # fires on Chapter 3's first lock
    assert [r.id for r in R.fired(camp, led)] == ["cr-steaming-south", "cr-night-raids"]
    assert [s.label for s in R.added_steps(camp, led, "ch1-proving")] == ["Steaming South noon", "03:00"]
    for pv in ("ch2-proving", "ch3-proving"):
        assert [s.label for s in R.added_steps(camp, led, pv)] == NIGHT
    hours = {s.label: s.overrides["site"]["local_hour"] for s in R.added_steps(camp, led, "ch2-proving")}
    # the First Proving's own dusk hour, so "dusk" means the same hour in every Proving
    dusk = {s.label: s.overrides for s in camp.puzzles["ch1-proving"].steps}["dusk"]["site"]["local_hour"]
    assert hours == {"Frostmarch 03:00": 3.0, "Frostmarch dusk": dusk, "Steaming South 03:00": 3.0, "Steaming South dusk": dusk}


def test_night_raids_judge_the_third_proving_at_night(camp):
    from irsense.wyrmsight.judge import judge
    led = ledger_to(camp, "ch3-p3-focal")
    v = judge(camp, led, "ch3-proving", candidate={}, prediction="yes",
              extra_steps=R.added_steps(camp, led, "ch3-proving"))
    assert v["passed"] and {r["step"] for r in v["requirements"]} >= set(NIGHT)


@pytest.mark.parametrize("height", [6000.0, 8000.0, 12000.0])
def test_a_second_proving_that_holds_by_day_holds_at_night(camp, height):
    """The drake on the wing stands out more over the night's cooler ground, so the shipped night raids pass for every
    patrol height that meets 2.3 (PLAN.md W82)."""
    led = ledger_to(camp, "ch2-proving", {"ch2-p3-climb": {"geometry.sensor_altitude_m": height}})
    led = led.lock(camp.puzzles["ch3-p1-blur"], {}, rationale="ref", campaign=camp)
    assert R.check(camp, led, "ch2-proving").passed


def test_night_raids_reopen_the_patrol_glass_when_dusk_breaks_the_second_proving(camp):
    """The reopening itself, with a hazier dusk (2 km visibility) than the shipped request so that a 6 km patrol falls
    short. The request names the Chapter 1 band too, but that cannot move this Proving, so it reopens 2.3 and 2.1 (at
    most two), pre-filled with the old answers; a 12 km patrol recovers it."""
    cr = camp.requests["cr-night-raids"]
    hazy = tuple(replace(a, steps=tuple(replace(s, overrides=merge(s.overrides, {"atmosphere": {"visibility_km": 2.0}}))
                                        if s.label == "Steaming South dusk" else s for s in a.steps)) for a in cr.add_steps)
    camp = replace(camp, requests={**camp.requests, cr.id: replace(cr, add_steps=hazy)})
    over = {"ch2-p1-thirsty": MW, "ch2-p3-climb": {"geometry.sensor_altitude_m": 6000.0}}
    led = ledger_to(camp, "ch2-proving", over)
    assert R.check(camp, led, "ch2-proving").passed                 # a fair save: it held before the night raids
    led = led.lock(camp.puzzles["ch3-p1-blur"], {}, rationale="ref", campaign=camp)
    rs = R.after_lock(camp, led, "ch3-p1-blur")
    by = {r["proving"]: r for r in rs}
    assert by["ch1-proving"]["passed"]
    r = by["ch2-proving"]
    assert r["id"] == "cr-night-raids" and not r["passed"] and r["kind"] == "scripted"
    assert [f["step"] for f in r["failing"]] == ["Steaming South dusk"]
    assert {c["puzzle"] for c in r["reopens"]} == {"ch2-p1-thirsty", "ch2-p3-climb"} and len(r["reopens"]) <= R.MAX_REOPENS
    assert {c["puzzle"]: c["best_passes"] for c in r["reopens"]}["ch2-p3-climb"]
    assert {c["puzzle"]: c["design"] for c in r["reopens"]} == over
    assert R.pending(rs) == [dict(id="cr-night-raids", proving="ch2-proving",
                                  reopens=[c["puzzle"] for c in r["reopens"]], offer_reference=None)]
    fixed = led.lock(camp.puzzles["ch2-p3-climb"], {"geometry.sensor_altitude_m": 12000.0}, reopened_by="cr-night-raids", campaign=camp)
    assert R.after_lock(camp, fixed, "ch2-p3-climb") == []


# ---- long patrols: the boiler's fuel is weighed (Chapter 4, C4-2; Zach: "Weigh the boiler's fuel")
def _with_patrol(camp, hours=4.0, on_lock="ch3-proving"):
    r = M.ChangeRequest(id="cr-test-patrol", title="Long patrols", on_lock=on_lock, add_steps=(),
                        reopens=("ch3-p2-aperture", "ch3-p3-focal"), mentors=("quartermaster",),
                        text=M.Text("The boiler must last the patrol."), pass_text=M.Text("It carries the fuel."),
                        source="test", patrol_h=hours)
    return replace(camp, requests={**camp.requests, r.id: r})


def test_patrol_hours_follow_the_ledger(camp):
    from irsense.wyrmsight.judge import patrol_hours
    c = _with_patrol(camp)
    assert patrol_hours(c, ledger_to(c, "ch3-p3-focal")) == 0.0
    assert patrol_hours(c, ledger_to(c, "ch3-proving")) == 4.0


def test_fuel_weight_reopens_the_lens_when_a_long_patrol_overloads_the_drake(camp):
    """A 90 mm lens fits the copper drake in Chapter 3 (5.74 kg of 6 kg); fuel for a 4-hour patrol (33 W, 0.66 kg)
    puts it over. The request reports the weight, reopens the lens width first (it restores the carry limit), and the
    reference lens recovers it."""
    c = _with_patrol(camp)
    over = {"ch3-p2-aperture": {"optics.aperture_diameter_m": 0.09}}
    led = ledger_to(c, "ch3-p3-focal", over)
    assert R.check(c, led, "ch3-proving", {}).passed                 # it held before the long patrol
    led = led.lock(c.puzzles["ch3-proving"], {}, rationale="ref", campaign=c)
    rs = R.after_lock(c, led, "ch3-proving")
    r = next(x for x in rs if x["proving"] == "ch3-proving")
    assert r["id"] == "cr-test-patrol" and not r["passed"] and r["step"] is None
    assert r["failing"] == [dict(step=None, metric="carry_kg", value=pytest.approx(6.397, abs=1e-3), required=6.0)]
    assert r["reopens"][0]["puzzle"] == "ch3-p2-aperture" and r["reopens"][0]["best_passes"]
    fixed = led.lock(c.puzzles["ch3-p2-aperture"], {"optics.aperture_diameter_m": 0.07}, reopened_by="cr-test-patrol", campaign=c)
    assert R.check(c, fixed, "ch3-proving").passed


def test_reference_path_carries_the_fuel(camp):
    c = _with_patrol(camp)
    led = ledger_to(c, "ch3-proving")
    r = next(x for x in R.after_lock(c, led, "ch3-proving") if x["proving"] == "ch3-proving")
    assert r["passed"] and r["id"] == "cr-test-patrol"
