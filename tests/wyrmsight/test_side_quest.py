"""The High Aeries side quest (PLAN.md, "Wyrmsight side quest: The High Aeries"): it stands apart from the main campaign
(its own instrument, order and unlock), and every number and claim its text states is the simulator's."""
import re
import shutil
from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from irsense import irst
from irsense.bands import BAND_PRESETS
from irsense.guided import merge
from irsense.irst_attribution import attribute
from irsense.wyrmsight import judge as J
from irsense.wyrmsight import ledger as L
from irsense.wyrmsight import requests as R
from irsense.wyrmsight.export import trade_study
from irsense.wyrmsight.loader import DATA_DIR, check, load_campaign, page_config
from irsense.wyrmsight.replay import progress, regrade
from irsense.wyrmsight.solve import reference_ledger

P1, P2, P3, PROVING = "sq-aeries-p1-thin-air", "sq-aeries-p2-colour", "sq-aeries-p3-floor", "sq-aeries-proving"
FLOOR = "geometry.source_altitude_m"


@pytest.fixture(scope="module")
def camp():
    return load_campaign()


@pytest.fixture(scope="module")
def main_ledger(camp):
    """The main campaign locked through the Second Proving."""
    return reference_ledger(camp, "ch3-p1-blur")


def _play(camp, led):
    q = camp.side_quests[0]
    for pid in q.puzzles:
        p = camp.puzzles[pid]
        led = led.lock(p, dict(p.test.reference_solution or {}), campaign=camp)
    return led


def _km(camp, pid, candidate, label, led=None):
    p = camp.puzzles[pid]
    v = J.preview(camp, led or reference_ledger(camp, pid), pid, candidate=candidate)["steps"][label]
    assert v["envelope_notices"] == [] and v["range_pd90_km"]["status"] == "within", (p.id, label)
    return v["range_pd90_km"]["value_km"]


# ----------------------------------------------------------------------------- it stands apart
def test_shape(camp):
    assert [q.id for q in camp.side_quests] == ["sq-aeries"]
    q = camp.side_quests[0]
    assert q.puzzles == (P1, P2, P3, PROVING) and q.proving == PROVING and q.quest_after == "ch2-proving"
    assert not q.economy and not q.learning
    assert all(camp.puzzles[p].quest == q.id for p in q.puzzles)
    assert not set(q.puzzles) & set(camp.puzzle_order())                      # optional: off the main order
    assert camp.order_for(camp.puzzles[P2]) == list(q.puzzles)
    assert camp.chapter_numbered(q.number) is q


def test_the_two_instruments_never_mix(camp, main_ledger):
    led = _play(camp, main_ledger)
    for page in ("irst", "imager"):
        assert led.overrides(page) == main_ledger.overrides(page)             # the main design does not move
    own = led.overrides("irst", "sq-aeries")
    assert own[("geometry")] == {"source_altitude_m": 3000.0} and own["band"]["name"] == "MWIR"
    # and the quest's puzzles read the quest's own entries only, whatever the player locked in the main campaign
    p = camp.puzzles[PROVING]
    alone = reference_ledger(camp, PROVING)
    assert J.puzzle_config(camp, led, p) == J.puzzle_config(camp, alone, p)
    # a design-driven request on a main Proving never offers a quest decision
    assert not {n for n in R.candidates(camp, led, "ch2-proving", None) if n.startswith("sq-")}
    assert R.after_lock(camp, led, PROVING) == []
    assert not L.may_reopen(camp, "design:ch2-proving", P2)


def test_progress_and_trade_study(camp, main_ledger):
    fresh = progress(camp, L.Ledger())["side_quests"][0]
    assert not fresh["open"] and not fresh["done"]
    assert progress(camp, main_ledger)["side_quests"][0]["open"]
    led = _play(camp, main_ledger)
    pr = progress(camp, led)
    assert pr["side_quests"][0]["done"] and pr["next"] == "ch3-p1-blur"
    text = trade_study(camp, replace(L.new_save(camp), ledger=led.entries))
    assert "## Side quest: The High Aeries" in text and "Chapter 101" not in text


def test_saves_and_share_links_carry_the_quest(camp, main_ledger):
    led = _play(camp, main_ledger)
    save = replace(L.new_save(camp), ledger=led.entries)
    back = L.save_from_json(L.save_to_json(save), camp)
    assert back.ledger == led.entries
    assert L.decode_share(L.encode_share(led), camp).overrides("irst", "sq-aeries") == led.overrides("irst", "sq-aeries")
    # a save made before side quests existed has no quest field, and still loads
    old = L.save_to_dict(replace(L.new_save(camp), ledger=main_ledger.entries))
    for e in old["ledger"]:
        del e["quest"]
    assert L.save_from_dict(old, camp).ledger == main_ledger.entries
    # an entry moved into the main design by hand is refused
    d = L.save_to_dict(save)
    d["ledger"][-1]["quest"] = None
    with pytest.raises(L.LedgerError, match="belongs to sq-aeries"):
        L.save_from_dict(d, camp)


def test_regrade_covers_the_quest(camp):
    q = reference_ledger(camp, PROVING)
    rep = regrade(camp, q)
    assert {r["puzzle"] for r in rep["regraded"]} == {P2, P3} and all(r["after"]["passed"] for r in rep["regraded"])
    assert [s["puzzle"] for s in rep["skipped"]] == [P1] and rep["requests"] == []


def test_api_lists_locks_and_hands_back(camp, main_ledger):
    from irsense_server.app import create_app
    client = TestClient(create_app())
    c = client.get("/api/wyrmsight/campaign").json()
    assert [ch["quest_after"] for ch in c["chapters"]] == [None] * len(c["chapters"])
    q = c["side_quests"][0]
    assert q["quest_after"] == "ch2-proving" and [p["id"] for p in q["puzzles"]] == [P1, P2, P3, PROVING]
    # inside the quest the position goes on to the quest's next puzzle, and its Proving hands back to the main campaign
    led = main_ledger.lock(camp.puzzles[P1], {}, campaign=camp)
    save = L.save_to_dict(replace(L.new_save(camp), ledger=led.entries))
    for pid, cand, pred, nxt in ((P2, {"band": "MWIR"}, "MWIR", P3), (P3, {FLOOR: 3000.0}, "up", PROVING),
                                 (PROVING, {}, "yes", "ch3-p1-blur")):
        r = client.post("/api/wyrmsight/lock", json=dict(save=save, puzzle=pid, candidate=cand, prediction=pred, answers={}, hints_used=0))
        assert r.status_code == 200, r.text
        out = r.json()
        save = out["save"]
        assert save["position"]["puzzle"] == nxt and out["requests"] == []
        assert out["verdict"]["prediction"]["correct"] is True and out["verdict"]["stars"]["insight"] == 3


@pytest.mark.parametrize("edit, message", [
    (("  after: ch2-proving\n", "  after: ch2-p1-thirsty\n"), "not a main chapter's Proving"),
    (("  after: ch2-proving\n", ""), "missing key 'after'"),
    (("  number: 101", "  number: 7"), "numbered from 101"),
    (("depends_on: [sq-aeries-p2-colour,", "depends_on: [ch2-p1-thirsty,"), "not in the same run"),
    # Chapter 4's concepts are not taught yet where the quest opens
    (("teaches: [thin-air, path-length]", "teaches: [thin-air, dark-current]"), "before any lesson introduces it"),
])
def test_loader_rules(tmp_path, edit, message):
    d = tmp_path / "data"
    shutil.copytree(DATA_DIR, d)
    f = d / "campaign" / "sq-high-aeries.yaml"
    s = f.read_text(encoding="utf-8")
    assert s.count(edit[0]) == 1
    f.write_text(s.replace(*edit), encoding="utf-8")
    _, issues = check(d)
    assert any(message in i.message for i in issues if i.level == "error"), [str(i) for i in issues]


# ----------------------------------------------------------------------------- what the text claims
def test_the_first_puzzles_glass_is_the_middle_glow_preset(camp):
    p = camp.puzzles[P1]
    assert page_config("irst", p.base) == page_config("irst", merge(BAND_PRESETS["MWIR"]["overrides"], p.base))


def _notes(camp, pid):
    return {r.id: r.note.text for r in camp.puzzles[pid].predict.reasons}


def test_stated_reaches(camp):
    high, valley = _km(camp, P1, {}, "high pass"), _km(camp, P1, {}, "valley")
    assert not 0.9 * valley / high <= 1.0 <= 1.1 * valley / high                # "no difference" does not pass
    m, f = _km(camp, P2, {"band": "MWIR"}, "Noon"), _km(camp, P2, {"band": "LWIR"}, "Noon")
    p2 = _notes(camp, P2)
    for t in p2.values():
        assert f"{m:.1f} km" in t and f"{f:.1f} km" in t, t
    mv, fv = _km(camp, P1, {}, "valley"), 43.6                              # the Far Glow's valley reach: checked below
    assert f"{mv:.1f} km" in p2["most-to-gain"] and f"{fv} km" in p2["most-to-gain"]
    low = _km(camp, P3, {FLOOR: 500.0}, "clear air")
    top = _km(camp, P3, {FLOOR: 4000.0}, "clear air")
    for t in _notes(camp, P3).values():
        assert f"{low:.1f} km" in t and f"{top:.1f} km" in t, t
    # no other number of km is stated in either puzzle's notes
    stated = set(re.findall(r"([\d.]+) km", " ".join([*p2.values(), *_notes(camp, P3).values()])))
    assert stated == {f"{x:.1f}" for x in (m, f, mv, fv, low, top)}


def test_why_the_middle_glow_wins_up_here(camp):
    """Lesson 2 and 2's notes: the Middle Glow was losing more to the air and gains more from thin air, mostly
    through transmission; the Far Glow meets a bright background and a wider blur at the glass."""
    p, led = camp.puzzles[P2], reference_ledger(camp, P2)

    def cfg(band, h):
        return J.step_config(camp, p, merge(J.puzzle_config(camp, led, p, {"band": band}), {"geometry": {"source_altitude_m": h}}),
                             p.steps[0].overrides)
    gain, tau, r = {}, {}, {}
    for b in ("MWIR", "LWIR"):
        a = attribute(cfg(b, 500.0), cfg(b, 4000.0))
        assert a["unit"] == "km" and a["old"] == pytest.approx({"MWIR": 68.6, "LWIR": 43.6}[b], abs=0.05)
        stage = {s["stage"]: s["effect"] for s in a["stages"] if s["changed"]}
        assert b == "LWIR" or max(stage, key=stage.get) == "transmission"
        gain[b] = a["total"]
        r[b] = irst.evaluate(cfg(b, 500.0), [60.0])
        tau[b] = float(np.asarray(r[b]["tau_band"])[0])
    assert gain["MWIR"] > 1.5 * gain["LWIR"]
    assert tau["MWIR"] < 0.3 and tau["LWIR"] > 0.5                              # "a large share" against "most gets through"
    assert float(r["LWIR"]["bg_e"][0]) > 10 * float(r["MWIR"]["bg_e"][0])       # the land glows brightly in the Far Glow
    assert float(r["LWIR"]["frac"][0]) < 0.5 * float(r["MWIR"]["frac"][0])      # its waves spread over more of the crystal


def test_haze_matters_low_and_not_at_the_watch_floor(camp):
    hazy = {h: _km(camp, P3, {FLOOR: h}, "valley haze") - _km(camp, P3, {FLOOR: h}, "clear air") for h in (500.0, 3000.0)}
    assert hazy[500.0] < -5.0 and 0.0 <= hazy[3000.0] < 1.0


def test_every_passing_floor_holds_the_proving(camp):
    """Any watch floor the third puzzle accepts also passes the Proving, by day, by night and over haze and fog."""
    base = reference_ledger(camp, P3)
    req3, req = camp.puzzles[P3].requirement[0].value, camp.puzzles[PROVING].requirement[0].value
    assert req <= req3
    for h in (3000.0, 4000.0):
        led = base.lock(camp.puzzles[P3], {FLOOR: h}, campaign=camp)
        v = J.preview(camp, led, PROVING)["steps"]
        km = {k: s["range_pd90_km"]["value_km"] for k, s in v.items()}
        assert min(km.values()) >= req and not any(s["envelope_notices"] for s in v.values())
        assert km["Haze and fog below"] >= km["Noon"]                           # "cost the fort none of its reach"
        assert abs(km["03:00"] - km["Noon"]) < 1.0                              # "within one km of its reach at noon"
