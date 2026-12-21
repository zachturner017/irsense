"""The /api/wyrmsight endpoints: campaign, puzzle, judge and lock for puzzle 1.1, and refusals."""
import pytest
from fastapi.testclient import TestClient

from irsense_server import create_app
from irsense.wyrmsight.judge import band_emission_fraction

MW, LW = "Middle Glow 3–5 µm", "Far Glow 8–12 µm"
GOOD = {"mwir-share": 0.015, "lwir-share": 0.25}


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


@pytest.fixture(scope="module")
def save(client):
    return client.get("/api/wyrmsight/campaign").json()["new_save"]


def body(save_, **kw):
    b = dict(save=save_, puzzle="ch1-p1-heat-seen", answers=GOOD, prediction=LW, hints_used=0)
    b.update(kw)
    return b


def test_campaign(client):
    c = client.get("/api/wyrmsight/campaign").json()
    assert c["title"] == "Wyrmsight" and [ch["number"] for ch in c["chapters"]] == [0, 1, 2, 3, 4]
    assert c["chapters"][0]["prologue"] is True
    assert [s["kind"] for s in c["chapters"][0]["sequence"]] == ["lesson", "puzzle", "puzzle"]
    p11 = c["chapters"][1]["puzzles"][0]
    assert p11["id"] == "ch1-p1-heat-seen" and p11["gradeable"] is True
    assert all(p["gradeable"] for ch in c["chapters"] for p in ch["puzzles"])     # every value frozen (task 5)
    assert c["new_save"]["format"] == "wyrmsight-save/1" and c["new_save"]["position"]["puzzle"] == "ch1-p1-heat-seen"
    assert c["mentors"]["alchemist"]["name"]
    # the Chapter 1 closing scene travels with the campaign; chapters without one say so
    o = c["chapters"][1]["outro"]
    assert o["title"] == "What the Glass Saw" and o["mentor"] == "artificer" and "two riders" in o["story"]
    assert [v["mentor"] for v in o["voices"]] == ["alchemist", "weather-scholar", "old-rider", "artificer"]
    assert c["chapters"][0]["outro"] is None and c["chapters"][2]["outro"] is None


def test_puzzle_hides_the_answers(client):
    p = client.get("/api/wyrmsight/puzzle/ch1-p1-heat-seen").json()
    assert p["predict"]["choices"] == [MW, LW] and "resolve" not in p["predict"]
    assert [a["id"] for a in p["answer"]] == ["mwir-share", "lwir-share"]
    assert p["answer"][0]["tolerance"] == {"rel": 0.25} and len(p["hints"]) == 4
    assert [h["tier"] for h in p["hint_ladder"]] == ["nudge", "equation", "worked_example", "first_step"]
    assert p["story"] and p["method"]["kind"] == "slice_table" and len(p["method"]["slices"]) == 19
    text = str(p)
    assert "misconception" not in text and "hot-means-short" not in text and "reference_solution" not in text
    assert client.get("/api/wyrmsight/puzzle/nope").status_code == 404


def test_unlocked_controls_carry_their_schema(client):
    p = client.get("/api/wyrmsight/puzzle/ch2-p3-climb").json()
    u = p["unlocked"][0]
    assert u["key"] == "geometry.sensor_altitude_m" and u["control"]["unit"] == "m" and (u["min"], u["max"]) == (3000.0, 12000.0)


def test_judge_and_lock_1_1(client, save):
    v = client.post("/api/wyrmsight/judge", json=body(save)).json()
    assert v["passed"] and v["answers"][1]["reference"] == pytest.approx(band_emission_fraction(8, 12, 305))
    r = client.post("/api/wyrmsight/lock", json=body(save, rationale="Warm drakes peak in the Far Glow."))
    assert r.status_code == 200, r.text
    out = r.json()
    s2 = out["save"]
    assert [e["puzzle"] for e in s2["ledger"]] == ["ch1-p1-heat-seen"]
    e = s2["ledger"][0]
    assert e["rationale"] == "Warm drakes peak in the Far Glow." and e["result"]["passed"] and e["prediction"]["correct"] is True
    assert s2["position"] == {"chapter": 1, "puzzle": "ch1-p2-brightest", "state": "brief"} and out["requests"] == []
    # locking the same puzzle again needs a change request
    r = client.post("/api/wyrmsight/lock", json=body(s2, rationale="again"))
    assert r.status_code == 422 and "change request" in r.json()["detail"]


@pytest.mark.parametrize("kw,status,msg", [
    (dict(prediction=None), 422, "prediction is required"),
    (dict(puzzle="ch1-p2-brightest", candidate={"band": "SWIR"}, prediction="LWIR", answers={}), 422, "SWIR"),
    (dict(puzzle="nope"), 422, "unknown puzzle"),
    (dict(answers=[1, 2]), 422, "must be an object"),
    (dict(hints_used="two"), 422, "integer"),
    (dict(save={"format": "wyrmsight-save/9"}), 422, "newer"),
])
def test_judge_refusals(client, save, kw, status, msg):
    r = client.post("/api/wyrmsight/judge", json=body(save, **kw))
    assert r.status_code == status and msg in r.json()["detail"]


def test_lock_refusals(client, save):
    r = client.post("/api/wyrmsight/lock", json=body(save, rationale=7))
    assert r.status_code == 422 and "rationale" in r.json()["detail"]
    r = client.post("/api/wyrmsight/lock", json=body(save, answers={"mwir-share": 0.5, "lwir-share": 0.5}, rationale="x"))
    assert r.status_code == 422 and "passes" in r.json()["detail"]


def test_existing_endpoints_untouched(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/irst/schema").status_code == 200


# ----------------------------------------------------------------------------- the Prologue (task T2)
def test_lesson(client):
    ls = client.get("/api/wyrmsight/lesson/ch0-l1-everything-glows").json()
    assert ls["story"].startswith("Dusk at the Aerie")
    kinds = [s["kind"] for s in ls["sections"]]
    assert "plot" in kinds and kinds[-1] == "derivation"
    der = ls["sections"][-1]["equation"]
    assert der["id"] == "wien-peak" and len(der["derivation"]) == 4 and "2897.8" in der["symbols"][2]["meaning"]
    assert client.get("/api/wyrmsight/lesson/nope").status_code == 404


def test_spectrum(client):
    from irsense.wyrmsight import formulas as F
    r = client.get("/api/wyrmsight/spectrum", params=[("t", 305), ("t", 1500), ("lo", 8), ("hi", 12)]).json()
    assert [c["temperature_k"] for c in r["curves"]] == [305, 1500]
    assert r["curves"][0]["peak_um"] == pytest.approx(F.peak_wavelength_um(305.0))
    assert r["curves"][0]["band_share"] == pytest.approx(F.band_emission_fraction(8, 12, 305.0))
    assert len(r["lam_um"]) == len(r["curves"][1]["radiance"])
    for bad in ([("t", 305), ("lo", 8)], [("t", 10)], [("t", 305), ("lo", 12), ("hi", 8)], [("t", 300)] * 7):
        assert client.get("/api/wyrmsight/spectrum", params=bad).status_code == 422, bad


def test_check_guided_step_shows_working_even_when_wrong(client):
    from irsense.wyrmsight import formulas as F
    v = client.post("/api/wyrmsight/check", json=dict(puzzle="ch0-p2-peak", answers={"peak-drake": 9.5, "peak-forge": 3.0,
                                                                                     "peak-stone": 11.6})).json()
    assert v["graded"] is False and v["passed"] is False and v["entry"] is None and v["stars"] == {"margin": 0, "insight": 0}
    by = {a["id"]: a for a in v["answers"]}
    assert by["peak-drake"]["passed"] and not by["peak-forge"]["passed"] and by["peak-forge"]["off"] == "high"
    assert by["peak-forge"]["reference"] == pytest.approx(F.peak_wavelength_um(1500.0))
    assert by["peak-forge"]["working"]["steps"]                     # a wrong answer shows the working (principle 7)


def test_check_slices_step(client):
    from irsense.wyrmsight import formulas as F
    ref = F.band_emission_fraction(8, 12, 250.0)
    v = client.post("/api/wyrmsight/check", json=dict(puzzle="ch0-p3-slices", answers={"stone-8-12": ref})).json()
    assert v["passed"] is True
    assert any("Adding the one-micron slices" in s for s in v["answers"][0]["working"]["steps"])


def test_prologue_last_step_serves_the_handoff(client):
    last = client.get("/api/wyrmsight/puzzle/ch0-p3-slices").json()
    assert last["handoff"]["title"] == "The First Real Glass" and "Alchemist" in last["handoff"]["story"]
    assert client.get("/api/wyrmsight/puzzle/ch0-p2-peak").json()["handoff"] is None
    assert client.get("/api/wyrmsight/puzzle/ch1-p1-heat-seen").json()["handoff"] is None


@pytest.mark.parametrize("payload,frag", [
    (dict(puzzle="ch1-p1-heat-seen", answers=GOOD), "graded"),
    (dict(puzzle="ch0-p2-peak", answers={}, prediction="x"), "answers only"),
])
def test_check_refusals(client, payload, frag):
    r = client.post("/api/wyrmsight/check", json=payload)
    assert r.status_code == 422 and frag in r.json()["detail"]


def test_guided_steps_cannot_be_locked(client, save):
    r = client.post("/api/wyrmsight/lock", json=dict(save=save, puzzle="ch0-p2-peak", answers={}, rationale="x"))
    assert r.status_code == 422 and "not recorded" in r.json()["detail"]


def test_show_working_after_a_miss(client, save):
    bad = {"mwir-share": 0.3, "lwir-share": 0.02}
    r = client.post("/api/wyrmsight/judge", json=body(save, answers=bad, show_working=True, hints_used=0))
    assert r.status_code == 422 and "whole hint ladder" in r.json()["detail"]
    v = client.post("/api/wyrmsight/judge", json=body(save, answers=bad, show_working=True, hints_used=4)).json()
    assert v["passed"] is False and all(a["reference"] is not None and a["working"] for a in v["answers"])
    r = client.post("/api/wyrmsight/judge", json=body(save, show_working="yes"))
    assert r.status_code == 422


def test_reasons_offered_without_notes_and_kept_on_lock(client, save):
    """UX item 2: the puzzle offers reasons but not their notes; the reason travels to the verdict and the ledger."""
    pz = client.get("/api/wyrmsight/puzzle/ch1-p1-heat-seen").json()
    assert pz["predict"]["reasons"] and all(set(r) == {"id", "text"} for r in pz["predict"]["reasons"])
    rid = pz["predict"]["reasons"][0]["id"]
    v = client.post("/api/wyrmsight/judge", json=body(save, reason={"id": rid, "text": "my own line"})).json()
    assert v["prediction"]["reason"]["own"] == "my own line" and v["prediction"]["reason"]["note"]
    r = client.post("/api/wyrmsight/lock", json=body(save, reason={"id": rid}, rationale="Far Glow carries it."))
    assert r.status_code == 200, r.text
    assert r.json()["save"]["ledger"][-1]["prediction"]["reason"] == {"id": rid}
    assert client.post("/api/wyrmsight/judge", json=body(save, reason={"id": "nope"})).status_code == 422
    fog = client.get("/api/wyrmsight/puzzle/ch2-p2-fog").json()
    assert fog["predict"]["kind"] == "none" and fog["predict"]["reasons"] == []


def test_lock_needs_no_rationale(client, save):
    """The ledger left the screen (Zach, 2026-12-13): a pass locks without a reason; the entry keeps an empty one."""
    r = client.post("/api/wyrmsight/lock", json=body(save))
    assert r.status_code == 200, r.text
    assert r.json()["save"]["ledger"][0]["rationale"] == ""
