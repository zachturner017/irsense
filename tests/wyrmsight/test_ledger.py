"""Ledger: replay, reopen, save and load round trip, migration, share link (technical doc, "Test strategy")."""
import copy
import json

import pytest

from irsense.bands import BAND_PRESETS
from irsense.cache import stable_hash
from irsense.config import Config
from irsense.guided import merge
from irsense.irst_config import IrstConfig
from irsense.wyrmsight import ledger as L
from irsense.wyrmsight import model as M
from irsense.wyrmsight.loader import load_campaign

# Test designs only: they exercise the ledger and are not puzzle answers (those come from solve/freeze, task 5).
LW, MW = {"band": "LWIR"}, {"band": "MWIR"}
ALT = {"geometry.sensor_altitude_m": 4000.0}


@pytest.fixture(scope="module")
def camp():
    return load_campaign()


def play(camp, *steps):
    led = L.Ledger()
    for pid, design in steps:
        led = led.lock(camp.puzzles[pid], design, rationale=f"why {pid}")
    return led


def chapter_one(camp, band=LW):
    return play(camp, ("ch1-p1-heat-seen", {}), ("ch1-p2-brightest", band), ("ch1-p3-roosting", {"site.local_hour": 19.0}),
                ("ch1-proving", band))


# ----------------------------------------------------------------------------- replay
def test_empty_ledger_is_the_defaults():
    led = L.Ledger()
    assert led.overrides("irst") == {} and led.overrides("imager") == {}
    assert led.config("irst").to_dict() == IrstConfig().to_dict()
    assert led.config("imager").to_dict() == Config().to_dict()


def test_replay_equals_the_merged_config(camp):
    """Chapter 1's band locks are on the imager page (PLAN.md W33). Band and detector stay per page (W35), so the
    IRST page keeps its own band."""
    led = chapter_one(camp, LW)
    want = merge({}, BAND_PRESETS["LWIR"]["overrides"])
    assert led.overrides("imager") == want
    assert led.config("imager").to_dict() == Config().with_overrides(want).to_dict()
    assert led.overrides("irst") == {}
    assert led.config("irst").to_dict() == IrstConfig().to_dict()


def test_band_lock_applies_the_whole_preset(camp):
    led = play(camp, ("ch1-p2-brightest", LW))
    cfg = led.config("imager")
    assert (cfg.band.lambda_min_um, cfg.band.lambda_max_um) == (8.0, 12.0)
    assert cfg.detector.qe_cut_off_um == BAND_PRESETS["LWIR"]["overrides"]["detector"]["qe_cut_off_um"]


def test_only_locked_keys_persist(camp):
    """1.3's hour is explored, not locked: it is recorded in the design but leaves the configs alone."""
    led = play(camp, ("ch1-p3-roosting", {"site.local_hour": 19.0}))
    e = led.active_entry("ch1-p3-roosting")
    assert e.design == {"site.local_hour": 19.0} and e.diff == {}
    assert led.overrides("imager") == {} and led.overrides("irst") == {}


def test_shared_sections_carry_to_the_other_page(camp):
    led = play(camp, ("ch1-p2-brightest", LW), ("ch2-p3-climb", ALT))
    img = led.overrides("imager")
    assert img["band"] == BAND_PRESETS["LWIR"]["overrides"]["band"]
    assert img["detector"]["qe_cut_off_um"] == BAND_PRESETS["LWIR"]["overrides"]["detector"]["qe_cut_off_um"]
    assert "geometry" not in img and "platform" not in img          # geometry stays per page
    assert led.overrides("irst")["geometry"] == {"sensor_altitude_m": 4000.0}
    assert led.config("imager").band.lambda_min_um == 8.0


def test_shared_part_drops_keys_the_other_page_does_not_offer():
    diff = {"detector": {"kind": "photon", "pitch_um": 12.0}, "atmosphere": {"wind_ms": 5.0, "rh_pct": 70.0},
            "scene": {"background": "sand"}}
    assert L.shared_part(diff, "irst") == {"atmosphere": {"rh_pct": 70.0}}


def test_band_and_detector_stay_per_page(camp):
    """PLAN.md W35: Chapter 2's patrol band (IRST) must not undo the First Proving's band (imager)."""
    led = play(camp, ("ch1-proving", LW), ("ch2-p1-thirsty", MW))
    assert led.config("imager").band.name == "LWIR" and led.config("irst").band.name == "MWIR"
    assert L.shared_part(BAND_PRESETS["MWIR"]["overrides"], "imager") == {}


def test_later_decisions_win(camp):
    led = play(camp, ("ch1-p2-brightest", MW), ("ch1-proving", LW))
    assert led.config("imager").band.name == "LWIR"


# ----------------------------------------------------------------------------- lock rules
def test_relock_needs_a_change_request(camp):
    led = chapter_one(camp)
    with pytest.raises(L.LedgerError, match="only a change request"):
        led.lock(camp.puzzles["ch1-proving"], MW)
    with pytest.raises(L.LedgerError, match="no locked decision"):
        L.Ledger().lock(camp.puzzles["ch1-proving"], MW, reopened_by="cr-steaming-south")


def test_illegal_designs_are_refused(camp):
    p = camp.puzzles["ch1-p2-brightest"]
    with pytest.raises(L.LedgerError, match="not one of"):
        L.Ledger().lock(p, {"band": "SWIR"})
    with pytest.raises(L.LedgerError, match="not unlocked"):
        L.Ledger().lock(p, {"optics.aperture_diameter_m": 0.3})
    with pytest.raises(L.LedgerError, match="outside the puzzle limits"):
        L.Ledger().lock(camp.puzzles["ch2-p3-climb"], {"geometry.sensor_altitude_m": 50.0})
    with pytest.raises(L.LedgerError, match="placeholder"):
        L.Ledger().lock(p, {"band": M.PLACEHOLDER})


def test_entry_provenance_hashes_the_page_config(camp):
    led = play(camp, ("ch1-p2-brightest", LW))
    e = led.entries[0]
    assert e.provenance["config_hash"] == stable_hash(led.config("imager").to_dict())
    assert set(e.provenance) == {"model_version", "schema_version", "config_hash"}
    # IRST-only keys are part of an IRST entry's hash (PLAN.md W6)
    f = play(camp, ("ch2-p1-thirsty", {"band": "MWIR"})).entries[0]
    assert f.provenance["config_hash"] == stable_hash(play(camp, ("ch2-p1-thirsty", {"band": "MWIR"})).config("irst").to_dict())
    other = IrstConfig().with_overrides(merge(play(camp, ("ch2-p1-thirsty", {"band": "MWIR"})).overrides("irst"),
                                              {"source": {"temperature_k": 400.0}}))
    assert stable_hash(other.to_dict()) != f.provenance["config_hash"]


# ----------------------------------------------------------------------------- reopen
def test_reopen_appends_and_supersedes(camp):
    led = chapter_one(camp, LW)
    old = led.active_entry("ch1-proving")
    led2 = led.lock(camp.puzzles["ch1-proving"], MW, rationale="humid air", reopened_by="cr-steaming-south", campaign=camp)
    assert led2.entries[:len(led.entries)] == led.entries                 # nothing edited
    new = led2.entries[-1]
    assert (new.supersedes, new.reopened_by) == (old.seq, "cr-steaming-south")
    assert led2.active_entry("ch1-proving") == new
    assert [e.design for e in led2.history("ch1-proving")] == [LW, MW]     # both versions kept
    assert led2.config("imager").band.name == "MWIR"
    led2.validate(camp)
    # a reopened decision can be reopened again (the termination limit is the request engine's, task 6)
    led3 = led2.lock(camp.puzzles["ch1-proving"], LW, reopened_by="cr-steaming-south", campaign=camp)
    assert led3.entries[-1].supersedes == new.seq and led3.config("imager").band.name == "LWIR"


def test_reopen_only_by_a_request_that_names_the_puzzle(camp):
    led = play(camp, ("ch1-p2-brightest", LW))
    with pytest.raises(L.LedgerError, match="does not reopen"):
        led.lock(camp.puzzles["ch1-p2-brightest"], MW, reopened_by="cr-steaming-south", campaign=camp)


def test_reopened_decision_leaves_later_ones_locked(camp):
    led = chapter_one(camp, LW).lock(camp.puzzles["ch2-p3-climb"], ALT)
    led = led.lock(camp.puzzles["ch1-proving"], MW, reopened_by="cr-steaming-south", campaign=camp)
    assert led.config("irst").geometry.sensor_altitude_m == 4000.0
    assert led.config("irst").band.name == "MWIR"


@pytest.mark.parametrize("mutate,msg", [
    (lambda es: [M.LedgerEntry(**{**vars(es[0]), "seq": 5})] + es[1:], "seq must be 0"),
    (lambda es: es + [M.LedgerEntry(**{**vars(es[1]), "seq": len(es)})], "locked twice"),
    (lambda es: es[:-1] + [M.LedgerEntry(**{**vars(es[-1]), "supersedes": None})], "go together"),
    (lambda es: es[:-1] + [M.LedgerEntry(**{**vars(es[-1]), "supersedes": 0})], "another puzzle"),
    (lambda es: es[:-1] + [M.LedgerEntry(**{**vars(es[-1]), "reopened_by": "cr-unknown"})], "does not reopen"),
    (lambda es: [M.LedgerEntry(**{**vars(es[0]), "page": "irst"})] + es[1:], "on the imager page"),
    (lambda es: [M.LedgerEntry(**{**vars(es[0]), "diff": {"band": {"name": "x"}}})] + es[1:], "diff does not match"),
    (lambda es: [M.LedgerEntry(**{**vars(es[0]), "design": {"band": "SWIR"}})] + es[1:], "not one of"),
    (lambda es: [M.LedgerEntry(**{**vars(es[0]), "puzzle": "ch9-nope"})] + es[1:], "unknown puzzle"),
])
def test_validate_catches_broken_ledgers(camp, mutate, msg):
    led = play(camp, ("ch1-p2-brightest", LW), ("ch1-proving", LW))
    led = led.lock(camp.puzzles["ch1-proving"], MW, reopened_by="cr-steaming-south", campaign=camp)
    led.validate(camp)
    broken = L.Ledger(tuple(mutate(list(led.entries))))
    with pytest.raises(L.LedgerError, match=msg):
        broken.validate(camp)


def test_validate_catches_an_invalid_replayed_config():
    bad = M.LedgerEntry(seq=0, puzzle="x", page="irst", design={}, diff={"atmosphere": {"rh_pct": 500.0}})
    with pytest.raises(L.LedgerError, match="not a valid configuration"):
        L.Ledger((bad,)).validate()


# ----------------------------------------------------------------------------- save game
def test_save_round_trip(camp):
    led = chapter_one(camp, LW).lock(camp.puzzles["ch1-proving"], MW, reopened_by="cr-steaming-south", campaign=camp)
    save = M.SaveGame(**{**vars(L.new_save(camp)), "ledger": led.entries,
                         "position": {"chapter": 2, "puzzle": "ch2-p1-thirsty", "state": "design"}})
    text = L.save_to_json(save)
    d = json.loads(text)
    assert d["format"] == "wyrmsight-save/1"
    assert d["campaign"] == {"id": "wyrmsight", "version": "0.1.0", "content_hash": camp.content_hash}
    assert set(d["engine"]) == {"model_version", "schema_version", "data_files"} and d["engine"]["data_files"]
    back = L.save_from_json(text, camp)
    assert back == save
    assert L.save_to_json(back) == text                        # byte-identical on a second round trip
    assert L.Ledger(back.ledger).config("irst").to_dict() == led.config("irst").to_dict()


def test_new_save_starts_at_the_first_brief(camp):
    s = L.new_save(camp)
    assert s.position == {"chapter": 1, "puzzle": "ch1-p1-heat-seen", "state": "brief"} and s.ledger == ()


def test_newer_and_foreign_saves_are_refused(camp):
    d = L.save_to_dict(L.new_save(camp))
    with pytest.raises(L.LedgerError, match="newer"):
        L.save_from_dict({**d, "format": "wyrmsight-save/2"})
    with pytest.raises(L.LedgerError, match="not a Wyrmsight save"):
        L.save_from_dict({**d, "format": "something-else/1"})
    with pytest.raises(L.LedgerError, match="unknown save keys"):
        L.save_from_dict({**d, "cheats": True})
    with pytest.raises(L.LedgerError, match="not valid JSON"):
        L.save_from_json("{")
    with pytest.raises(L.LedgerError, match="position state"):
        L.save_from_dict({**d, "position": {"state": "flying"}})


def test_older_saves_are_migrated(camp, monkeypatch):
    d = L.save_to_dict(L.new_save(camp))
    old = {k: v for k, v in d.items() if k != "player"}
    old["format"] = "wyrmsight-save/0"
    with pytest.raises(L.LedgerError, match="no migration from save format 0"):
        L.save_from_dict(old)
    monkeypatch.setitem(L.MIGRATIONS, 0, lambda x: {**x, "player": {"lens": "real"}})
    assert L.save_from_dict(old).player == {"lens": "real"}


def test_tampered_save_is_refused(camp):
    led = play(camp, ("ch1-p2-brightest", LW))
    d = L.save_to_dict(M.SaveGame(**{**vars(L.new_save(camp)), "ledger": led.entries}))
    d["ledger"][0]["diff"] = {"band": {"lambda_min_um": 8.0, "lambda_max_um": 12.0}}     # filter edges only
    with pytest.raises(L.LedgerError, match="diff does not match"):
        L.save_from_dict(d, camp)


def test_save_naming_a_removed_puzzle_resumes_at_chapter_start(camp):
    d = L.save_to_dict(L.new_save(camp))
    d["position"] = {"chapter": 1, "puzzle": "ch1-p9-gone", "state": "design"}
    assert L.save_from_dict(d, camp).position == {"chapter": 1, "puzzle": None, "state": "design"}


# ----------------------------------------------------------------------------- share link
def test_share_link_round_trip(camp):
    led = chapter_one(camp, LW).lock(camp.puzzles["ch2-p3-climb"], ALT)
    led = led.lock(camp.puzzles["ch1-proving"], MW, reopened_by="cr-steaming-south", campaign=camp)
    tok = L.encode_share(led)
    assert tok.startswith("w1.") and all(c.isalnum() or c in "-_." for c in tok)
    back = L.decode_share(tok, camp)
    for page in M.PAGES:
        assert back.config(page).to_dict() == led.config(page).to_dict()
    assert [(e.puzzle, e.design, e.rationale) for e in back.active()] == [(e.puzzle, e.design, e.rationale) for e in led.active()]
    assert L.encode_share(back) == tok


def test_share_link_is_compressed(camp):
    led = chapter_one(camp, LW)
    raw = json.dumps([[e.puzzle, e.design, e.rationale] for e in led.active()]).encode()
    assert len(L.encode_share(led)) < len(raw)


@pytest.mark.parametrize("token,msg", [
    ("x1.abc", "not a Wyrmsight share link"),
    ("w1.!!!!", "could not be read"),
    ("w1." + L._b64u(b"not deflate"), "could not be read"),
])
def test_bad_share_links_are_refused(camp, token, msg):
    with pytest.raises(L.LedgerError, match=msg):
        L.decode_share(token, camp)


def _deflate(b: bytes) -> str:
    import zlib
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    return "w1." + L._b64u(co.compress(b) + co.flush())


def test_share_link_limits_and_moves(camp):
    with pytest.raises(L.LedgerError, match="too large"):
        L.decode_share(_deflate(b" " * (L.SHARE_MAX_BYTES + 10)), camp)          # decompression bomb guard
    with pytest.raises(L.LedgerError, match="unknown puzzle"):
        L.decode_share(_deflate(json.dumps([["ch9-x", {}, ""]]).encode()), camp)
    with pytest.raises(L.LedgerError, match="not one of"):                    # every move is re-validated
        L.decode_share(_deflate(json.dumps([["ch1-p2-brightest", {"band": "SWIR"}, ""]]).encode()), camp)
    with pytest.raises(L.LedgerError, match="malformed"):
        L.decode_share(_deflate(json.dumps([["ch1-p2-brightest"]]).encode()), camp)


def test_ledger_entries_are_not_aliased(camp):
    design = {"band": "LWIR"}
    led = L.Ledger().lock(camp.puzzles["ch1-p2-brightest"], design)
    design["band"] = "MWIR"
    assert led.entries[0].design == {"band": "LWIR"}
    ov = led.overrides("imager")
    ov["band"]["name"] = "changed"
    assert led.overrides("imager")["band"]["name"] == "LWIR"
