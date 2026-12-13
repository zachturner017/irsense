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
    assert c["title"] == "Wyrmsight" and [ch["number"] for ch in c["chapters"]] == [1, 2]
    p11 = c["chapters"][0]["puzzles"][0]
    assert p11["id"] == "ch1-p1-heat-seen" and p11["gradeable"] is True
    assert c["chapters"][0]["puzzles"][1]["gradeable"] is False         # still placeholders
    assert c["new_save"]["format"] == "wyrmsight-save/1" and c["new_save"]["position"]["puzzle"] == "ch1-p1-heat-seen"
    assert c["mentors"]["alchemist"]["name"]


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
    assert u["key"] == "geometry.sensor_altitude_m" and u["control"]["unit"] == "m" and (u["min"], u["max"]) == (100.0, 12000.0)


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
    (dict(puzzle="ch1-p2-brightest", candidate={"band": "LWIR"}, prediction="LWIR", answers={}), 422, "PLACEHOLDER"),
    (dict(puzzle="nope"), 422, "unknown puzzle"),
    (dict(answers=[1, 2]), 422, "must be an object"),
    (dict(hints_used="two"), 422, "integer"),
    (dict(save={"format": "wyrmsight-save/9"}), 422, "newer"),
])
def test_judge_refusals(client, save, kw, status, msg):
    r = client.post("/api/wyrmsight/judge", json=body(save, **kw))
    assert r.status_code == status and msg in r.json()["detail"]


def test_lock_refusals(client, save):
    r = client.post("/api/wyrmsight/lock", json=body(save))
    assert r.status_code == 422 and "rationale" in r.json()["detail"]
    r = client.post("/api/wyrmsight/lock", json=body(save, answers={"mwir-share": 0.5, "lwir-share": 0.5}, rationale="x"))
    assert r.status_code == 422 and "passes" in r.json()["detail"]


def test_existing_endpoints_untouched(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/irst/schema").status_code == 200
