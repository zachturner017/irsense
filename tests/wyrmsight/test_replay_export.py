"""Task 7's remaining endpoints: preview, replay with the regrade report, the trade-study export and the codex."""
import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from irsense.wyrmsight import judge as J
from irsense.wyrmsight import ledger as L
from irsense.wyrmsight import teaching as T
from irsense.wyrmsight.export import trade_study
from irsense.wyrmsight.loader import load_campaign
from irsense.wyrmsight.replay import IMPROVED, progress, replay

ALT = "geometry.sensor_altitude_m"


@pytest.fixture(scope="module")
def camp():
    return load_campaign()


def played(camp, upto=None, override=None):
    """The reference path as a player would leave it: each design judged, then locked with its verdict cached.
    ``override`` = (puzzle, design, cached result) locks that puzzle differently, as an older engine might have."""
    led = L.Ledger()
    for pid in camp.puzzle_order():
        if pid == upto:
            break
        p = camp.puzzles[pid]
        design = dict(p.test.reference_solution or {})
        pred = None if p.predict.kind == "none" else p.predict.choices[0] if p.predict.choices else 0.0
        if override and override[0] == pid:
            design, result = override[1], override[2]
        elif p.answer:
            result = dict(passed=True, margin=None, stars=dict(margin=0, insight=3))
        else:
            v = J.judge(camp, led, pid, candidate=design, prediction=pred)
            result = dict(passed=v["passed"], margin=v["margin"], stars=v["stars"])
        led = led.lock(p, design, rationale=f"Because of {pid}.", prediction=dict(kind=p.predict.kind, value=pred),
                       result=result, campaign=camp)
    return replace(L.new_save(camp), ledger=led.entries)


# ----------------------------------------------------------------------------- preview
def test_preview_gives_curves_and_no_grade(camp):
    led = L.Ledger(played(camp, upto="ch2-p3-climb").ledger)
    p = J.preview(camp, led, "ch2-p3-climb", candidate={ALT: 6000.0})
    st = p["steps"]["humid haze"]
    assert st["range_pd90_km"]["value_km"] == pytest.approx(31.38, abs=0.05)      # the frozen reference value
    assert len(st["ranges_km"]) == len(st["snr"]) and st["envelope_notices"] == []
    text = json.dumps(p)
    assert "passed" not in text and "stars" not in text and "required" not in text


def test_preview_refuses_illegal_moves(camp):
    led = L.Ledger()
    with pytest.raises(J.JudgeError, match="limits|outside|between"):
        J.preview(camp, led, "ch2-p3-climb", candidate={ALT: 20000.0})
    with pytest.raises(J.JudgeError):
        J.preview(camp, led, "ch2-p3-climb", candidate={"band": "LWIR"})
    with pytest.raises(J.JudgeError, match="no engine step"):
        J.preview(camp, led, "ch1-p1-heat-seen")


# ----------------------------------------------------------------------------- replay and regrade
def test_replay_same_engine_does_not_regrade(camp):
    save = played(camp)
    out = replay(camp, save)
    assert out["engine"]["changed"] is False and out["regrade"] is None and out["save"] is save
    assert out["progress"]["next"] is None and all(ch["done"] for ch in out["progress"]["chapters"])
    assert out["configs"]["imager"]["band"]["name"] == "LWIR" and out["configs"]["irst"]["band"]["name"] == "MWIR"


def test_forced_regrade_of_the_reference_path_changes_nothing(camp):
    out = replay(camp, played(camp), force=True)
    rep = out["regrade"]
    assert [r["puzzle"] for r in rep["regraded"]] == ["ch1-p2-brightest", "ch1-proving", "ch2-p1-thirsty", "ch2-p3-climb",
                                                      "ch2-proving", "ch3-p2-aperture", "ch3-p3-focal", "ch3-proving",
                                                      "ch4-p2-frost", "ch4-p3-cold", "ch4-p4-readout", "ch4-p5-ember",
                                                      "ch4-proving"]
    assert not any(r["changed"] for r in rep["regraded"]) and not rep["flagged"] and rep["requests"] == []
    assert {s["puzzle"] for s in rep["skipped"]} == {"ch1-p1-heat-seen", "ch1-p3-roosting", "ch2-p2-fog", "ch3-p1-blur",
                                                   "ch4-p1-cup"}


def test_engine_change_regrades_and_flags_a_lost_pass(camp):
    """An older engine passed 2.3 at 5 km; this one does not. The save is flagged, the Second Proving is re-run and
    fails, and a change request for it comes back pending. The returned save carries the current engine."""
    save = played(camp, override=("ch2-p3-climb", {ALT: 5000.0}, dict(passed=True, margin=1.01, stars=dict(margin=0, insight=3))))
    save = replace(save, engine=dict(save.engine, model_version="0.1.0"))
    out = replay(camp, save)
    assert out["engine"] == dict(changed=True, differences=["model_version"])
    rep = out["regrade"]
    assert rep["flagged"] and rep["now_failing"] == ["ch2-p3-climb"]
    climb = next(r for r in rep["regraded"] if r["puzzle"] == "ch2-p3-climb")
    assert climb["changed"] and climb["before"]["passed"] and not climb["after"]["passed"]
    assert [r["id"] for r in rep["requests"]] == ["design:ch2-proving"] and rep["requests"][0]["text"] == IMPROVED
    new = out["save"]
    assert new.engine == L.engine_provenance()
    assert [q["id"] for q in new.pending_requests] == ["design:ch2-proving"]
    assert "ch2-p3-climb" in new.pending_requests[0]["reopens"]
    assert new.position["state"] == "change_request" and new.position["puzzle"] == new.pending_requests[0]["reopens"][0]


def test_stars_changes_are_reported_both_ways(camp):
    save = played(camp)
    e = next(x for x in save.ledger if x.puzzle == "ch1-proving")
    tampered = replace(e, result=dict(e.result, stars=dict(margin=0, insight=1)))
    save = replace(save, ledger=tuple(tampered if x.seq == e.seq else x for x in save.ledger))
    r = next(x for x in replay(camp, save, force=True)["regrade"]["regraded"] if x["puzzle"] == "ch1-proving")
    assert r["changed"] and r["before"]["stars"]["insight"] == 1 and r["after"]["stars"] != r["before"]["stars"]


def test_progress_of_a_new_save(camp):
    p = progress(camp, L.Ledger())
    assert p["locked"] == [] and p["next"] == "ch1-p1-heat-seen" and p["total"] == 18
    assert [ch["number"] for ch in p["chapters"]] == [1, 2, 3, 4]                    # the Prologue has no Proving


# ----------------------------------------------------------------------------- trade study
def test_trade_study_lists_every_decision_and_reopen(camp):
    save = played(camp, upto="ch2-p1-thirsty")
    led = L.Ledger(save.ledger).lock(camp.puzzles["ch1-proving"], {"band": "LWIR"}, rationale="Still the Far Glow.",
                                     reopened_by="cr-steaming-south", campaign=camp)
    save = replace(save, ledger=led.entries)
    md = trade_study(camp, save)
    assert md.startswith("# Wyrmsight: trade study")
    assert "## Chapter 1: " in md and "## Chapter 2" not in md
    for p in ("Can Heat Be Seen?", "Brightest Is Not Best", "The First Proving: Choose the Glow"):
        assert f"### {p}" in md
    assert "- Decision: band = LWIR" in md and "Because of ch1-p2-brightest." in md
    assert "## Change requests" in md and "The Aerie redeploys to the Steaming South" in md and "Still the Far Glow." in md
    assert md.count("### The First Proving") == 1                               # the superseded entry is not repeated
    assert trade_study(camp, save) == md                                        # deterministic


def test_export_cli(camp, tmp_path, capsys):
    from irsense.wyrmsight.cli import main
    f = tmp_path / "s.wyrmsight.json"
    f.write_text(L.save_to_json(played(camp, upto="ch1-p3-roosting")))
    assert main(["export", str(f)]) == 0
    assert "### Brightest Is Not Best" in capsys.readouterr().out
    out = tmp_path / "t.md"
    assert main(["export", str(f), "-o", str(out)]) == 0 and out.read_text().startswith("# Wyrmsight")
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    assert main(["export", str(bad)]) == 1


# ----------------------------------------------------------------------------- codex
def test_codex_breed_page(camp):
    c = T.codex(camp, "copper-drake")
    f = c["figures"]
    assert c["name"] == "Copper drake" and "game assumptions" in c["assumption"]
    assert f["temperature_k"] == 305.0 and f["peak_um"] == pytest.approx(2897.77 / 305, rel=0.01)
    shares = {b["name"]: b["share"] for b in f["bands"]}
    assert shares["LWIR"] > shares["MWIR"] and f["richest_band"] == "LWIR"
    assert f["body"][100] == pytest.approx(0.9 * f["blackbody"][100])
    with pytest.raises(KeyError):
        T.codex(camp, "nope")


# ----------------------------------------------------------------------------- the API
@pytest.fixture(scope="module")
def client():
    from irsense_server import create_app
    return TestClient(create_app())


def test_api_preview(client, camp):
    s = L.save_to_dict(played(camp, upto="ch2-p3-climb"))
    r = client.post("/api/wyrmsight/preview", json=dict(save=s, puzzle="ch2-p3-climb", candidate={ALT: 6000.0}))
    assert r.status_code == 200, r.text
    assert list(r.json()["steps"]) == ["humid haze"]
    r = client.post("/api/wyrmsight/preview", json=dict(save=s, puzzle="ch2-p3-climb", candidate={ALT: 99999.0}))
    assert r.status_code == 422


def test_api_replay_and_export(client, camp):
    s = L.save_to_dict(played(camp))
    r = client.post("/api/wyrmsight/replay", json=dict(save=s))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["regrade"] is None and out["engine"]["changed"] is False and out["save"]["format"] == "wyrmsight-save/1"
    assert client.post("/api/wyrmsight/replay", json=dict(save=s, force_regrade="yes")).status_code == 422
    r = client.post("/api/wyrmsight/export/trade-study", json=dict(save=s))
    assert r.status_code == 200 and r.json()["format"] == "markdown" and "### The Second Proving" in r.json()["text"]


def test_api_codex(client):
    c = client.get("/api/wyrmsight/campaign").json()
    assert {"id": "copper-drake", "name": "Copper drake", "kind": "breed"} in c["codex"]
    r = client.get("/api/wyrmsight/codex/copper-drake")
    assert r.status_code == 200 and r.json()["figures"]["richest_band"] == "LWIR"
    assert client.get("/api/wyrmsight/codex/nope").status_code == 404


# ----------------------------------------------------------------------------- task 8 additions
def test_preview_imager_carries_the_day(camp):
    p = J.preview(camp, L.Ledger(), "ch1-p3-roosting", candidate={"site.local_hour": 6.0})
    d = p["steps"]["the roost"]["diurnal"]
    assert len(d["hours"]) == len(d["target_k"]) == len(d["background_k"]) and d["hour"] == 6.0


def test_step_attribution_noon_to_dusk(camp):
    a = J.step_attribution(camp, L.Ledger(), "ch1-proving", {"band": "LWIR"})
    (c,) = a["comparisons"]
    assert (c["from_step"], c["to_step"]) == ("noon", "dusk") and c["separable"]
    top = max(c["stages"], key=lambda s: abs(s["effect"]))
    assert top["stage"] == "surface" and top["effect"] < 0          # the drake's skin cools toward dusk
    assert J.step_attribution(camp, L.Ledger(), "ch1-p2-brightest", {"band": "MWIR"})["comparisons"] == []


def test_choice_predictions_resolve_from_the_reference(camp):
    led = L.Ledger(played(camp, upto="ch1-p2-brightest").ledger)
    v = J.judge(camp, led, "ch1-p2-brightest", candidate={"band": "MWIR"}, prediction="MWIR")
    assert v["prediction"]["correct"] is True and v["prediction"]["answer"] == "MWIR" and v["stars"]["insight"] == 3
    v = J.judge(camp, led, "ch1-p2-brightest", candidate={"band": "MWIR"}, prediction="LWIR")
    assert v["prediction"]["correct"] is False


def test_right_prediction_hidden_until_the_estimate_holds(camp):
    v = J.judge(camp, L.Ledger(), "ch1-p3-roosting", candidate={"site.local_hour": 12.0},
                answers={"hardest-hours": [9.0, 10.0]}, prediction="midday")
    assert v["prediction"]["correct"] is False and v["prediction"]["answer"] is None
    v = J.judge(camp, L.Ledger(), "ch1-p3-roosting", candidate={"site.local_hour": 12.0},
                answers={"hardest-hours": [5.5, 7.0]}, prediction="midday")
    assert v["prediction"]["answer"] == "dawn or dusk"


def test_api_attribution(client, camp):
    s = L.save_to_dict(L.new_save(camp))
    r = client.post("/api/wyrmsight/attribution", json=dict(save=s, puzzle="ch1-proving", candidate={"band": "LWIR"}))
    assert r.status_code == 200 and r.json()["comparisons"][0]["to_step"] == "dusk"
    r = client.post("/api/wyrmsight/attribution", json=dict(save=s, puzzle="ch1-proving", candidate={"band": "SWIR"}))
    assert r.status_code == 422


def test_estimates_kept_in_the_save_are_regraded(camp):
    """Task 9: an entry keeps the slate answers that passed, so a regrade re-judges the estimate (W39)."""
    p = camp.puzzles["ch1-p1-heat-seen"]
    ans = {"mwir-share": 0.0143, "lwir-share": 0.267}
    v = J.judge(camp, L.Ledger(), p.id, answers=ans, prediction="Far Glow 8–12 µm")
    led = L.Ledger().lock(p, {}, rationale="r", prediction=dict(kind="choice", value="Far Glow 8–12 µm"),
                          result=dict(passed=v["passed"], margin=v["margin"], stars=v["stars"]), answers=ans, campaign=camp)
    assert led.entries[0].answers == ans
    save = replace(L.new_save(camp), ledger=led.entries)
    again = L.save_from_json(L.save_to_json(save), camp)                 # the answers survive the save file
    rep = replay(camp, again, force=True)["regrade"]
    assert rep["skipped"] == [] and [r["puzzle"] for r in rep["regraded"]] == [p.id] and not rep["regraded"][0]["changed"]


def test_a_draft_in_the_position_round_trips(camp):
    save = replace(L.new_save(camp), position=dict(chapter=1, puzzle="ch1-p1-heat-seen", state="design",
                                                   draft=dict(puzzle="ch1-p1-heat-seen", phase="design", answers={"mwir-share": "1.5"})))
    assert L.save_from_json(L.save_to_json(save), camp).position["draft"]["answers"] == {"mwir-share": "1.5"}
    bad = L.save_to_dict(save)
    bad["position"]["draft"] = "x"
    with pytest.raises(L.LedgerError, match="position"):
        L.save_from_dict(bad, camp)


def test_api_lock_keeps_the_answers(client, camp):
    s = L.save_to_dict(L.new_save(camp))
    r = client.post("/api/wyrmsight/lock", json=dict(save=s, puzzle="ch1-p1-heat-seen", prediction="Far Glow 8–12 µm",
                                                    answers={"mwir-share": 0.0143, "lwir-share": 0.267}, rationale="r"))
    assert r.status_code == 200, r.text
    assert r.json()["save"]["ledger"][0]["answers"] == {"mwir-share": 0.0143, "lwir-share": 0.267}
