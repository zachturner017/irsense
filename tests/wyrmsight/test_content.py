"""Wyrmsight content: every file loads, every reference resolves, every key exists, and broken content is reported
with its file and line (technical doc, "Test strategy": test_content.py)."""
import re
import shutil
from pathlib import Path

import pytest

from irsense import explain, guided
from irsense.bands import BAND_PRESETS
from irsense.wyrmsight import model as M
from irsense.wyrmsight.cli import main as wyrmsight_main
from irsense.wyrmsight.loader import (DATA_DIR, PRESETS, ContentError, candidate_overrides, check, content_hash, load_campaign,
                                      page_config, page_controls)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def campaign():
    return load_campaign()


# ----------------------------------------------------------------------------- the shipped content
def test_shipped_content_has_no_errors():
    c, issues = check()
    assert c is not None
    assert [str(i) for i in issues if i.level == "error"] == []
    # warnings are placeholders only
    assert all("PLACEHOLDER" in i.message for i in issues if i.level == "warning")


def test_campaign_shape(campaign):
    """Prologue plus Chapters 1-2 (slice one: six puzzles, two Provings, one change request, game design doc "Slice
    one"), then Chapter 3 (three puzzles and its Proving, PLAN.md C3-3) and Chapter 4 (five puzzles and its Proving,
    PLAN.md C4-5); the Prologue's two guided steps are ungraded (PLAN.md W26)."""
    assert [ch.number for ch in campaign.chapters] == [0, 1, 2, 3, 4]
    assert campaign.chapters[0].prologue and not campaign.chapters[0].proving
    ps = [p for p in campaign.puzzles.values() if p.graded and p.quest is None]      # side quests: test_side_quest.py
    assert [p.id for p in campaign.puzzles.values() if not p.graded] == ["ch0-p2-peak", "ch0-p3-slices"]
    assert sum(not p.is_proving for p in ps if p.chapter <= 2) == 6
    assert sum(not p.is_proving for p in ps if p.chapter == 3) == 3
    assert sum(not p.is_proving for p in ps if p.chapter == 4) == 5
    assert [p.id for p in ps if p.is_proving] == ["ch1-proving", "ch2-proving", "ch3-proving", "ch4-proving"]
    assert list(campaign.requests) == ["cr-steaming-south", "cr-night-raids", "cr-long-patrol"]
    for ch in campaign.chapters[1:]:
        assert ch.puzzles[-1] == ch.proving
    assert campaign.puzzle_order() == [p.id for p in ps]
    # the economy starts with Chapter 3, so the slice-one chapters keep the grades they were frozen with
    assert [ch.number for ch in campaign.chapters if ch.economy] == [3, 4]


def test_unlocked_keys_and_presets_exist(campaign):
    for p in campaign.puzzles.values():
        for u in p.unlocked:
            if u.key:
                assert u.key in page_controls(p.page), (p.id, u.key)
            elif u.preset == "crystal":
                assert set(u.choices) <= set(PRESETS["crystal"]), p.id
            else:
                assert set(u.choices) <= {k for k, v in BAND_PRESETS.items() if v["enabled"]}, p.id


def test_band_choice_applies_the_whole_preset(campaign):
    """A band choice sets the detector family with the filter, never only the filter edges."""
    p = campaign.puzzles["ch1-p2-brightest"]
    for name in ("MWIR", "LWIR"):
        ov = candidate_overrides(p, {"band": name})
        assert ov == BAND_PRESETS[name]["overrides"]
        cfg = page_config(p.page, guided.merge(p.base, ov))
        assert cfg.band.lambda_min_um == BAND_PRESETS[name]["overrides"]["band"]["lambda_min_um"]
        assert cfg.detector.qe_cut_off_um == BAND_PRESETS[name]["overrides"]["detector"]["qe_cut_off_um"]


def test_numeric_candidate_sets_its_key(campaign):
    p = campaign.puzzles["ch2-p3-climb"]
    assert candidate_overrides(p, {"geometry.sensor_altitude_m": 4500.0}) == {"geometry": {"sensor_altitude_m": 4500.0}}


def test_every_config_block_builds(campaign):
    """Base plus each step builds a valid page config (the loader checks this; asserted here end to end)."""
    for p in campaign.puzzles.values():
        page_config(p.page, p.base)
        for s in p.steps:
            page_config(p.page, guided.merge(p.base, s.overrides))
    for r in campaign.requests.values():
        for a in r.add_steps:
            target = campaign.puzzles[a.proving]
            for s in a.steps:
                page_config(target.page, guided.merge(target.base, s.overrides))


def test_uses_resolve_into_overrides(campaign):
    p = campaign.puzzles["ch2-p1-thirsty"]
    south = next(s for s in p.steps if s.label == "Steaming South")
    assert south.overrides == campaign.regions["steaming-south"].overrides["irst"]
    assert p.base == guided.merge(campaign.breeds["copper-drake"].overrides["irst"],
                                  campaign.settings["aerie-patrol"].overrides["irst"])


def test_regions_match_the_guided_scenarios(campaign):
    """The game's Steaming South and Frostmarch are the explorer's humid-band air (one source of truth)."""
    for rid, ref in (("steaming-south", guided._TROPICAL), ("frostmarch", guided._ARCTIC)):
        for page in M.PAGES:
            assert campaign.regions[rid].overrides[page] == ref


def test_lexicon_keys_exist(campaign):
    for e in campaign.lexicon:
        kinds = [x for x in (e.key, e.preset, e.output) if x] + (["concept"] if e.concept else [])
        assert len(kinds) == 1, e.term
        if e.key:
            pages = [e.page] if e.page else list(M.PAGES)
            assert any(e.key in page_controls(pg) for pg in pages), e.term
    glow = next(e for e in campaign.lexicon if e.term == "Glow-colour")
    assert glow.preset == "band"                      # never the filter-edge keys


def test_plot_ids_match_the_explorer():
    assert set(M.PLOT_IDS["imager"]) == set(explain.EXPLAINERS)
    src = (ROOT / "web" / "src" / "plots" / "IrstPlots.tsx").read_text()
    comps = set(re.findall(r"export function Irst(\w+?)(?:Plot|Panel)\b", src))
    assert {c.lower() for c in comps} == set(M.PLOT_IDS["irst"])


def test_explain_keys_exist(campaign):
    for p in campaign.puzzles.values():
        assert set(p.debrief.explain) <= set(explain.EXPLAINERS), p.id


def test_placeholders_are_listed(campaign, tmp_path):
    """Every value is frozen from engine runs (task 5); a PLACEHOLDER put back is listed and blocks grading."""
    assert campaign.placeholders() == {}
    for p in campaign.puzzles.values():
        for r in p.requirement:
            assert isinstance(r.value, float)
    d = _copy(tmp_path)
    _edit(d, CH1, "must_fail: [{band: LWIR}]\n\n", "must_fail: [{band: PLACEHOLDER}]\n\n")
    _edit(d, CH2, "value: 17.5, steps: [Steaming South]}", "value: PLACEHOLDER, steps: [Steaming South]}")
    ph = load_campaign(d).placeholders()
    assert ph == {"ch1-p2-brightest": ["test.must_fail[0].band"], "ch2-p1-thirsty": ["requirement[0].value"]}


def test_content_hash_is_stable_and_sensitive(tmp_path, campaign):
    assert content_hash() == campaign.content_hash == content_hash(DATA_DIR)
    d = _copy(tmp_path)
    assert content_hash(d) == campaign.content_hash
    (d / "campaign" / "ch1.yaml").write_text((d / "campaign" / "ch1.yaml").read_text() + "\n# edit\n")
    assert content_hash(d) != campaign.content_hash


def test_placeholder_sentinel():
    assert M.PLACEHOLDER is M._Placeholder()
    import copy, pickle
    assert copy.deepcopy(M.PLACEHOLDER) is M.PLACEHOLDER
    assert pickle.loads(pickle.dumps(M.PLACEHOLDER)) is M.PLACEHOLDER


# ----------------------------------------------------------------------------- broken content is reported
def _copy(tmp_path) -> Path:
    d = tmp_path / "data"
    shutil.copytree(DATA_DIR, d)
    return d


def _edit(d: Path, rel: str, old: str, new: str) -> None:
    p = d / rel
    s = p.read_text()
    assert old in s, f"test setup: {old!r} not in {rel}"
    p.write_text(s.replace(old, new, 1))


def _errors(d: Path) -> list:
    _c, issues = check(d)
    return [i for i in issues if i.level == "error"]


def _line_of(d: Path, rel: str, text: str) -> int:
    return next(i for i, line in enumerate((d / rel).read_text().splitlines(), 1) if text in line)


CH1, CH2, REQ = "campaign/ch1.yaml", "campaign/ch2.yaml", "campaign/requests.yaml"
BROKEN = [
    # (file, old, new, expected message fragment, line marker or None)
    (CH1, "    mentor: alchemist\n", "    mentor: alchemist\n    colour: red\n", "unknown key 'colour'", "colour: red"),
    (CH1, "{preset: band, choices: [MWIR, LWIR]}", "{preset: band, choices: [MWIR, VLWIR]}", "not an enabled band preset", None),
    (CH1, "{key: site.local_hour, min: 0.0, max: 24.0}", "{key: site.hour, min: 0.0, max: 24.0}", "'site.hour' is not a control of the imager page", None),
    (CH2, "{key: geometry.sensor_altitude_m, min: 3000.0, max: 12000.0}", "{key: geometry.sensor_altitude_m, min: 3000.0, max: 25000.0}",
     "outside the schema's hard limits", None),
    (CH2, "{key: geometry.sensor_altitude_m, min: 3000.0, max: 12000.0}", "{key: geometry.sensor_altitude_m}",
     "needs puzzle limits", None),
    (CH1, "must_fail: [{band: LWIR}]\n\n", "must_fail: [{band: SWIR}]\n\n", "fairness designs must be legal moves", None),
    (CH2, "reference_solution: {geometry.sensor_altitude_m: 6000.0}", "reference_solution: {geometry.sensor_altitude_m: 50.0}",
     "outside the puzzle limits", None),
    (CH2, "{atmosphere: {fog_visibility_km: 0.3, fog_depth_m: 200.0}}", "{atmosphere: {fog_visibility_km: 0.3, fog_depth_m: -5.0}}",
     "is not a valid irst configuration", "fog_depth_m: -5.0"),
    (CH2, "{label: Frostmarch, use: [region:frostmarch]}\n    unlocked", "{label: Frostmarch, use: [region:glass-sea]}\n    unlocked",
     "unknown region 'glass-sea'", None),
    (CH1, "    reopened_by: [cr-steaming-south, cr-night-raids]\n", "    reopened_by: [cr-night-raids]\n",
     "does not list 'cr-steaming-south' in reopened_by", None),
    (REQ, "reopens: [ch1-proving]", "reopens: [ch2-p3-climb]", "is played after 'ch1-proving'", None),
    (REQ, "reopens: [ch1-proving]", "reopens: [ch1-p3-roosting]", "locks no decision", None),
    (CH1, "  plots:\n    irst: [pd, spectrum, shootout]", "  plots:\n    irst: [pd, heatmap]", "'heatmap' is not a irst plot", None),
    (CH1, "    debrief:\n      explain: [diurnal]", "    debrief:\n      explain: [contrast_vs_time]", "not an explain.py key", None),
    (CH2, "    solve: {rule: reference", "    stars: {thrift: [1.0, 0.8, 0.6]}\n    solve: {rule: reference",
     "thrift stars need the SWaP-C economy", None),
    (CH2, "    solve: {rule: reference", "    stars: {margin: [1.3, 1.1, 1.6]}\n    solve: {rule: reference",
     "three increasing ratios", None),
    (CH2, "    type: optimize\n", "    type: diagnose\n", "needs the limiting-factor verdict", None),
    (CH1, "resolve: {reference_choice: band}", "resolve: {reference_choice: site.local_hour}",
     "reference_choice names an unlocked control whose choices are the prediction's choices", None),
    (CH2, "depends_on: [ch2-p1-thirsty, ch2-p3-climb]", "depends_on: [ch2-p1-thirsty, ch2-p4-later]", "unknown puzzle 'ch2-p4-later'", None),
    (CH1, "  - id: ch1-p3-roosting\n", "  - id: ch1-p2-brightest\n", "duplicate puzzle id", None),
    (CH1, "    brief: >\n      A copper drake crosses", "    brief: {story: no-such-text}\n    old_brief: >\n      A copper drake crosses",
     "story text 'no-such-text' not found", None),
    (CH2, "      - {metric: range_pd90_km, op: \">=\", value: 17.5, steps: [Steaming South]}",
     "      - {metric: range_pd90_km, op: \">=\", value: twenty, steps: [Steaming South]}", "expected a number or PLACEHOLDER", None),
    (CH2, "steps: [Steaming South]}", "steps: [Glass Sea]}", "steps must list step labels", None),
    (CH1, "metric: crossover_hours", "metric: range_pd90_cum_km", "not available on the imager page", None),
    (CH1, "    debrief:\n      explain: [diurnal]", "    debrief:\n      misconceptions:\n        - {id: x, when: teatime, text: wrong}",
     "'teatime' is not a prediction choice", None),
    (CH1, "    locks: [band]\n    reopened_by", "    locks: [band, site.local_hour]\n    reopened_by", "locked but not unlocked", None),
    ("equations.yaml", "'f_{slice}': share", "'f_{cell}': share", "symbol 'f_{cell}' is not written as it appears in latex", None),
    (CH2, "resolve: {best_at_step: {control: band, step: Steaming South}}", "resolve: {best_at_step: {control: band, step: Glass Sea}}",
     "step 'Glass Sea' is not one of this puzzle's steps", None),
    (CH2, "resolve: {trend: {control: geometry.sensor_altitude_m, same_within: 0.05}}",
     "resolve: {trend: {control: geometry.sensor_altitude_m, same_within: 5}}", "trend takes control", None),
    (CH2, "resolve: {verdict: {pass: \"yes\", fail: \"no\"}}", "resolve: {verdict: {pass: \"maybe\", fail: \"no\"}}",
     "verdict takes pass", None),
    ("breeds.yaml", "area_m2: 6.0", "area_m2: -6.0", "breed 'copper-drake' is not a valid irst configuration", None),
    ("lexicon.yaml", "key: optics.cold_shield_efficiency", "key: optics.cold_shield", "is not a control of the", None),
    (CH1, "        The Far Glow crystals are growing.", "        The Far Glow crystals are growing 12 times faster.",
     "an outro states no numbers", None),
    (CH1, "    - mentor: old-rider\n", "    - mentor: hask\n", "unknown mentor 'hask'", "mentor: hask"),
    ("campaign/ch0.yaml", "\npuzzles:\n", "\noutro: {title: Too Soon, mentor: artificer, story: The end.}\n\npuzzles:\n",
     "the Prologue has no outro", None),
    ("lexicon.yaml", "{term: Heat-light, real: Thermal infrared radiance, concept: true}",
     "{term: Heat-light, real: Thermal infrared radiance, concept: true, key: site.local_hour}", "exactly one of key", None),
]


# where an error is reported when it is not the edited file: the side that holds the dangling reference
REPORTED_IN = {"does not list 'cr-steaming-south' in reopened_by": REQ}


@pytest.mark.parametrize("rel,old,new,msg,marker", BROKEN, ids=[b[3][:40] for b in BROKEN])
def test_broken_content_is_reported(tmp_path, rel, old, new, msg, marker):
    d = _copy(tmp_path)
    _edit(d, rel, old, new)
    errs = _errors(d)
    hits = [e for e in errs if msg in e.message]
    assert hits, f"expected an error containing {msg!r}; got:\n" + "\n".join(map(str, errs))
    assert any(e.file == REPORTED_IN.get(msg, rel) for e in hits), [str(e) for e in hits]
    if marker:
        assert any(e.line == _line_of(d, rel, marker) for e in hits), [str(e) for e in hits]
    with pytest.raises(ContentError):
        load_campaign(d)


def test_invalid_yaml_reports_the_line(tmp_path):
    d = _copy(tmp_path)
    _edit(d, CH2, "    title: Valley Fog\n", "    title: [Valley Fog\n")
    errs = _errors(d)
    assert any(e.file == CH2 and "invalid YAML" in e.message and e.line for e in errs)


def test_missing_file(tmp_path):
    d = _copy(tmp_path)
    (d / REQ).unlink()
    assert any(e.file == REQ and "cannot read" in e.message for e in _errors(d))


# ----------------------------------------------------------------------------- CLI
def test_cli_check_ok(capsys):
    assert wyrmsight_main(["check", "-q"]) == 0
    out = capsys.readouterr().out
    assert "0 error(s)" in out and "18 puzzles (4 Provings), 2 guided steps, 14 lessons" in out


def test_cli_check_reports_errors(tmp_path, capsys):
    d = _copy(tmp_path)
    _edit(d, CH1, "    mentor: alchemist\n", "    mentor: wizard\n")
    assert wyrmsight_main(["check", "--data", str(d)]) == 1
    err = capsys.readouterr().err
    assert f"{CH1}:{_line_of(d, CH1, 'mentor: wizard')}: error:" in err and "unknown mentor 'wizard'" in err


def test_irsense_entry_point_dispatches(capsys):
    from irsense.cli import main
    assert main(["wyrmsight", "check", "-q"]) == 0
    assert "0 error(s)" in capsys.readouterr().out


# ----------------------------------------------------------------------------- UX item 8: equation cards
def _card_parts(card) -> dict:
    """The four parts of a reference card, in the order the card shows them."""
    return dict(words=card["card"], equation=card["latex"],
                substitution=card["substitution"]["tex"] if card["substitution"] else None,
                symbols=card["symbols"])


def test_chapter_one_outro_pays_off_the_chapter(campaign):
    """The closing scene (Zach, 2026-12-19): the Prologue's riders come back, told by the Master Artificer, and each
    mentor whose puzzle it pays off speaks. Its claims rest on what passing the chapter guarantees."""
    ch1 = next(c for c in campaign.chapters if c.number == 1)
    o = ch1.outro
    assert o is not None and o.mentor == "artificer"
    assert o.story.story == "ch1-outro-what-the-glass-saw" and "same two riders" in o.story.text
    # the Prologue opened with the riders at dusk and a poor glass; the outro answers both
    prologue = (DATA_DIR / "story" / "prologue-aerie-calls.md").read_text()
    assert "Two riders" in prologue and "poor glass" in prologue and "poor glass" in o.story.text
    # each voice belongs to a mentor of the chapter (or the teller), in play order of what it pays off
    voices = [v.mentor for v in o.voices]
    assert voices == ["alchemist", "weather-scholar", "old-rider", "artificer"]
    by_mentor = {campaign.puzzles[p].mentor for p in ch1.puzzles} | {o.mentor, "old-rider"}
    assert set(voices) <= by_mentor and all(m in campaign.mentors for m in voices)
    # the claims: the Far Glow (LWIR) is the only design that passes the First Proving, and 1.1's larger share is LWIR's
    proving = campaign.puzzles[ch1.proving]
    assert proving.test.reference_solution == {"band": "LWIR"} and {"band": "MWIR"} in proving.test.must_fail
    assert "Far Glow" in o.story.text and "Far Glow" in o.voices[0].text.text
    p12 = campaign.puzzles["ch1-p2-brightest"]
    assert p12.test.reference_solution == {"band": "MWIR"}       # "the brightest glow is not the furthest reach" at noon
    # the last line points to Chapter 2's opening (the redeploy request has fired by the chapter end)
    assert "south" in o.voices[-1].text.text and "coast" in o.voices[-1].text.text
    assert all(not any(ch.isdigit() for ch in t) for t in [o.story.text, *(v.text.text for v in o.voices)])
    assert all(c.outro is None for c in campaign.chapters if c.number != 1)


def test_story_chapters_carry_on_from_the_last_playable_one(campaign):
    """Chapters 5 to 7 are story only: outside every list that grades or orders play, with known mentors and no numbers."""
    assert [s.number for s in campaign.story_chapters] == [5, 6, 7]
    assert not {s.id for s in campaign.story_chapters} & {c.id for c in campaign.all_chapters()}
    for s in campaign.story_chapters:
        assert len(s.scenes) == 3 and s.scenes[0].title == s.title
        for x in s.scenes:
            assert x.story.text and not any(ch.isdigit() for ch in x.story.text)
            assert {x.mentor, *(v.mentor for v in x.voices)} <= set(campaign.mentors)


@pytest.mark.parametrize("rel,old,new,msg", [
    ("campaign/story-ch5.yaml", "In the air it is", "At 9 km it is", "a story chapter states no numbers"),
    ("campaign/story-ch5.yaml", "    mentor: clockwright\n", "    mentor: nobody\n", "unknown mentor 'nobody'"),
    ("campaign/story-ch6.yaml", "  number: 6", "  number: 8", "carry on from Chapter 4 in order"),
    ("campaign/story-ch7.yaml", "\nscenes:\n", "\npuzzles: []\nscenes:\n", "unknown key 'puzzles'"),
])
def test_broken_story_chapter_is_reported(tmp_path, rel, old, new, msg):
    d = _copy(tmp_path)
    _edit(d, rel, old, new)
    assert any(msg in i.message for i in _errors(d))


def test_every_equation_card_has_four_parts(campaign):
    """Every card, in every place it is served (puzzle, hint ladder, lesson, on its own), has words, the equation, a
    substitution line with numbers and no result, and its symbols written as they appear in the equation."""
    from irsense.wyrmsight import formulas as F
    from irsense.wyrmsight import teaching as T
    cards = [(eq.id, None, T.equation_card(eq)) for eq in campaign.equations.values()]
    for p in campaign.puzzles.values():
        cards += [(e, p, T.equation_card(campaign.equations[e], p)) for e in p.needs]
        cards += [(t["equation"]["id"], p, t["equation"]) for t in T.hint_ladder(campaign, p) if isinstance(t.get("equation"), dict)]
    for ls in campaign.lessons.values():
        cards += [(s["equation"]["id"], None, s["equation"]) for s in T.lesson(campaign, ls)["sections"] if "equation" in s]
    assert len(cards) > len(campaign.equations)
    for eid, p, card in cards:
        parts = _card_parts(card)
        assert all(parts.values()), (eid, p and p.id, [k for k, v in parts.items() if not v])
        assert all(s["tex"] in card["latex"] and s["meaning"] for s in card["symbols"]), eid
        eq = campaign.equations[eid]
        # numbers go in, the answer does not: no form of the formula's result appears on the line
        nums, source = T.card_numbers(eq, p)
        value = F.evaluate(eq.formula, nums)
        shown = {f"{value:.1f}", f"{value:.2f}", f"{value * 100:.1f}", f"{value * 100:.2f}"}
        assert not any(v in parts["substitution"] for v in shown), (eid, parts["substitution"])
        assert source == ("example" if p is None else "puzzle"), (eid, p and p.id)   # a puzzle's card uses its numbers


def test_card_substitution_uses_the_puzzles_first_number(campaign):
    from irsense.wyrmsight import teaching as T
    p = campaign.puzzles["ch1-p1-heat-seen"]
    wien = T.equation_card(campaign.equations["wien-peak"], p)["substitution"]
    assert wien["source"] == "puzzle" and "{305\\ \\mathrm{K}}" in wien["tex"]
    band = T.equation_card(campaign.equations["band-share-sum"], p)["substitution"]["tex"]
    assert band.startswith("f_{3\\text{--}5") and "f_{3\\text{--}4} + f_{4\\text{--}5}" in band
    p3 = campaign.puzzles["ch0-p3-slices"]
    band = T.equation_card(campaign.equations["band-share-sum"], p3)["substitution"]["tex"]
    assert band.count("+") == 3 and "(T = 250" in band
    alone = T.equation_card(campaign.equations["wien-peak"])["substitution"]
    assert alone["source"] == "example" and "{1000\\ \\mathrm{K}}" in alone["tex"]


def test_prologue_hands_off_to_chapter_one(campaign):
    """The Prologue's last step carries the Artificer's handoff (Zach, 2026-12-19): a charge, not a conclusion. It names
    1.1's task without its answer, states no numbers, and leaves the riders' return to Chapter 1's closing scene."""
    steps = [campaign.puzzles[x] for x in campaign.chapters[0].puzzles]
    assert campaign.chapters[0].prologue and [p.handoff is not None for p in steps] == [False, True]
    h = steps[-1].handoff
    assert steps[-1].mentor == "artificer" and h.title == "The First Real Glass"
    text = h.story.text
    assert not any(c.isdigit() for c in text)
    assert "Alchemist" in text and "crystal" in text and "heat-light" in text      # 1.1, the Alchemist's crystals
    first = campaign.puzzles[campaign.chapters[1].puzzles[0]]
    assert first.id == "ch1-p1-heat-seen" and first.mentor == "alchemist"
    assert "Far Glow" not in text and "Middle Glow" not in text                    # no answer given away
    assert not any(p.handoff for p in campaign.puzzles.values() if p.chapter != 0)


@pytest.mark.parametrize("old,new,msg", [
    ("    handoff:\n      title: The First Real Glass\n      story: {story: prologue-handoff-first-glass}\n", "",
     "the Prologue's last step, and only it, carries the handoff"),
    ("    graded: false\n    title: \"0.2 Where", "    graded: false\n    handoff: {title: Early, story: Too soon.}\n    title: \"0.2 Where",
     "the Prologue's last step, and only it, carries the handoff"),
    ("story: {story: prologue-handoff-first-glass}", "story: Grow it by the 3rd.", "a handoff states no numbers"),
    ("handoff:\n      title: The First Real Glass\n", "handoff:\n      title: The First Real Glass\n      mentor: alchemist\n",
     "unknown key 'mentor'"),
])
def test_broken_handoff_is_reported(tmp_path, old, new, msg):
    d = _copy(tmp_path)
    _edit(d, "campaign/ch0.yaml", old, new)
    assert any(msg in e.message for e in _errors(d)), [str(e) for e in _errors(d)]


def test_handoff_only_in_the_prologue(tmp_path):
    d = _copy(tmp_path)
    _edit(d, CH1, "    title: Can Heat Be Seen?\n", "    title: Can Heat Be Seen?\n    handoff: {title: Onward, story: Go south.}\n")
    assert any("only the Prologue's last step has a handoff" in e.message for e in _errors(d))


def test_chapter_three_numbers_match_the_design(campaign):
    """3.1's spec sheet and answer arguments are the glass the reference ledger has at that point, not typed numbers."""
    from irsense.wyrmsight.judge import puzzle_config
    from irsense.wyrmsight.loader import page_config
    from irsense.wyrmsight.solve import reference_ledger
    p = campaign.puzzles["ch3-p1-blur"]
    cfg = page_config(p.page, puzzle_config(campaign, reference_ledger(campaign, p.id), p))
    for row in p.method.args["rows"]:
        sect, name = row["key"].split(".")
        assert getattr(getattr(cfg, sect), name) == pytest.approx(row["value"]), row
    a = p.answer[0].args
    assert a["f_number"] == pytest.approx(cfg.optics.focal_length_m / cfg.optics.aperture_diameter_m)
    assert a["wavelength_um"] == pytest.approx((cfg.band.lambda_min_um + cfg.band.lambda_max_um) / 2)


# ---- Chapter 4's game-layer pieces (PLAN.md C4-5)
CH4 = "campaign/ch4.yaml"


@pytest.mark.parametrize("old,new,msg", [
    ("mount:copper-drake, region:steaming-south", "mount:wyvern, region:steaming-south", "no carry limit for 'wyvern'"),
    ("{label: Longest drinking time, key: detector.max_integration_ms, value: 10.0}",
     "{label: Longest drinking time, output: sky_glow, value: 10.0}", "a row takes label, key"),
    ("{metric: background_fill_max, op: \"<=\", value: 1.0}", "{metric: background_fill_max, op: \"<=\", value: PLACEHOLDER}",
     "solve sets the first requirement only"),
])
def test_chapter_four_content_rules(tmp_path, old, new, msg):
    d = _copy(tmp_path)
    _edit(d, CH4, old, new)
    assert any(msg in e.message for e in _errors(d)), [str(e) for e in _errors(d)]


def test_a_mount_needs_an_economy_limit_not_a_breed(campaign):
    """The scout drake carries a glass but is never hunted: it is a carry limit in economy.yaml, not a breed."""
    p = campaign.puzzles["ch4-p2-frost"]
    assert "mount:scout-drake" in p.uses and "scout-drake" not in campaign.breeds
