"""Teaching principles (Zach, 2026-12-13; PLAN.md W25-W30): every puzzle opens in the story, declares what it teaches
and the equations it needs, gives support for each, climbs a four-tier hint ladder, and only tests what a lesson has
already introduced. Every number the player is shown comes from the engine's Planck function."""
import math
import shutil
from pathlib import Path

import pytest

from irsense.radiometry import C, H, KB
from irsense.wyrmsight import formulas as F
from irsense.wyrmsight import model as M
from irsense.wyrmsight import teaching as T
from irsense.wyrmsight.loader import DATA_DIR, ContentError, check, load_campaign


@pytest.fixture(scope="module")
def campaign():
    return load_campaign()


# ----------------------------------------------------------------------------- the shipped content follows the rules
def test_every_puzzle_and_lesson_opens_in_the_story(campaign):
    for p in campaign.puzzles.values():
        assert p.story.text.strip(), p.id
    for ls in campaign.lessons.values():
        assert ls.story.text.strip(), ls.id


def test_every_needed_equation_has_support_it_can_give(campaign):
    for p in campaign.puzzles.values():
        assert set(p.support) == set(p.needs), p.id
        for e in p.needs:
            assert set(p.support[e]) <= set(campaign.equations[e].supports()), (p.id, e)


def test_teach_before_test_in_play_order(campaign):
    introduced = set()
    for kind, xid in campaign.sequence():
        if kind == "lesson":
            introduced |= set(campaign.lessons[xid].teaches)
            continue
        p = campaign.puzzles[xid]
        assert set(p.teaches) <= introduced, xid
        assert {campaign.equations[e].concept for e in p.needs} <= introduced, xid


def test_hint_ladders(campaign):
    for p in campaign.puzzles.values():
        if p.is_proving:
            continue
        tiers = p.hints.tiers()
        assert tiers[0] == "nudge" and tiers[-1] == "first_step", p.id
        if p.needs:
            assert tiers == M.HINT_TIERS, p.id
            assert p.hints.equation in p.needs and p.hints.worked_example in p.needs, p.id


def test_estimates_come_with_a_method(campaign):
    for p in campaign.puzzles.values():
        if p.type == "estimate":
            assert p.method is not None, p.id


def test_the_prologue(campaign):
    ch0 = campaign.chapters[0]
    assert ch0.prologue and ch0.number == 0 and ch0.proving == ""
    assert ch0.sequence == (("lesson", "ch0-l1-everything-glows"), ("puzzle", "ch0-p2-peak"), ("puzzle", "ch0-p3-slices"))
    lesson = campaign.lessons["ch0-l1-everything-glows"]
    assert any(s.kind == "plot" and s.ref == "spectrum" for s in lesson.sections)
    assert any(s.kind == "derivation" and s.ref == "wien-peak" for s in lesson.sections)
    peak = campaign.puzzles["ch0-p2-peak"]
    assert sorted(a.args["temperature_k"] for a in peak.answer) == [250.0, 305.0, 1500.0]
    assert not any(p.graded for p in campaign.puzzles.values() if p.chapter == 0)
    assert all(campaign.puzzles[pid].chapter > 0 for pid in campaign.puzzle_order())


def test_slices_step_does_not_answer_puzzle_1_1(campaign):
    """0.3 teaches the method on another body (PLAN.md W27), so 1.1 is still worked out, not copied."""
    s03, p11 = campaign.puzzles["ch0-p3-slices"], campaign.puzzles["ch1-p1-heat-seen"]
    assert {a.args["temperature_k"] for a in s03.answer}.isdisjoint({a.args["temperature_k"] for a in p11.answer})


def test_1_1_ladder_follows_the_brief(campaign):
    """Look at the peak; the peak equation; a worked example at another temperature; the first slice."""
    p = campaign.puzzles["ch1-p1-heat-seen"]
    assert p.hints.equation == "wien-peak" and p.hints.worked_example == "band-share-sum"
    we = campaign.equations["band-share-sum"].worked_example
    assert we.given["temperature_k"] not in {a.args["temperature_k"] for a in p.answer}
    assert p.method.kind == "slice_table" and p.method.args["temperature_k"] == 305.0


# ----------------------------------------------------------------------------- numbers come from the engine
def test_wien_constant_matches_planck_theory():
    """b = hc / (x k) with x the root of x = 5(1 - e^-x); the engine's curve peaks there to 1e-6."""
    x = 5.0
    for _ in range(60):
        x = 5.0 * (1.0 - math.exp(-x))
    b_theory = H * C / (x * KB) * 1e6
    assert F.wien_constant_um_k() == pytest.approx(b_theory, rel=1e-6)
    for t in (250.0, 305.0, 1500.0):
        assert F.peak_wavelength_um(t) * t == pytest.approx(b_theory, rel=1e-6)


def test_slices_add_up_to_the_band():
    rows = F.emission_slices(250.0, 1.0, 20.0, 1.0)
    assert len(rows) == 19 and rows[0]["lo_um"] == 1.0 and rows[-1]["hi_um"] == 20.0
    band = sum(r["fraction"] for r in rows if 8.0 <= r["lo_um"] < 12.0)
    assert band == pytest.approx(F.band_emission_fraction(8.0, 12.0, 250.0), rel=1e-9)
    with pytest.raises(ValueError):
        F.emission_slices(250.0, 1.0, 20.5, 1.0)


def test_cards_and_examples_fill_in_engine_numbers(campaign):
    for eq in campaign.equations.values():
        c = T.equation_card(eq)
        blob = " ".join([c["card"] or ""] + [s["meaning"] for s in c["symbols"]] + [s["text"] for s in c["derivation"]]
                        + [c["worked_example"]["text"] if c["worked_example"] else ""])
        assert "{" not in blob and "}" not in blob, eq.id
    ex = T.worked_example(campaign.equations["wien-peak"])
    assert ex["result"] == pytest.approx(F.peak_wavelength_um(1000.0))
    assert f"{F.wien_constant_um_k():.1f}" in ex["text"]


def test_hint_ladder_rendering(campaign):
    tiers = T.hint_ladder(campaign, campaign.puzzles["ch1-p1-heat-seen"])
    assert [t["tier"] for t in tiers] == list(M.HINT_TIERS)
    assert "λ_peak = b / T" in tiers[1]["text"] and tiers[1]["equation"]["id"] == "wien-peak"
    assert "%" in tiers[2]["text"]


def test_judge_checks_the_peak_answers(campaign):
    from irsense.wyrmsight import judge as J
    a = next(x for x in campaign.puzzles["ch0-p2-peak"].answer if x.id == "peak-drake")
    assert J._answer_reference(a, {}) == pytest.approx(F.peak_wavelength_um(305.0))
    assert J._working(a, J._answer_reference(a, {}))["steps"]


# ----------------------------------------------------------------------------- broken teaching content is refused
def _copy(tmp_path) -> Path:
    d = tmp_path / "data"
    shutil.copytree(DATA_DIR, d)
    return d


def _edit(d: Path, rel: str, old: str, new: str) -> None:
    p = d / rel
    s = p.read_text()
    assert old in s, f"test setup: {old!r} not in {rel}"
    p.write_text(s.replace(old, new, 1))


CH0, CH1, CH2, EQ = "campaign/ch0.yaml", "campaign/ch1.yaml", "campaign/ch2.yaml", "equations.yaml"
BROKEN = [
    # needs an equation with no support (the enforcement rule in the brief)
    (CH1, "    support: {wien-peak: [card, worked_example], band-share-sum: [card, worked_example]}\n",
     "    support: {wien-peak: [card, worked_example]}\n", "gives no support for it"),
    # no story opening (the other enforcement rule)
    (CH1, "  - id: ch1-p2-brightest\n    type: choose\n", "  - id: ch1-p2-brightest\n    type: choose\n    story_removed: x\n",
     "unknown key 'story_removed'"),
    (CH0, "    before: ch0-p2-peak\n", "    before: ch0-p2-peak\n    oops: 1\n", "unknown key 'oops'"),
    # support a kind the equation does not have
    (CH1, "band-share-sum: [card, worked_example]}", "band-share-sum: [card, derivation]}", "has no derivation"),
    # an unknown support kind
    (CH1, "band-share-sum: [card, worked_example]}", "band-share-sum: [card, lecture]}", "expected one or more of"),
    # teach before test: drop the crossover lesson, so 1.3 tests an idea nobody introduced
    (CH1, "    teaches: [thermal-contrast, crossover]\n    builds_on: [emission]\n",
     "    teaches: [thermal-contrast]\n    builds_on: [emission]\n", "'crossover' is tested before any lesson introduces it"),
    # a lesson that builds on something not yet introduced
    (CH2, "    builds_on: [spectrum, band-share]\n", "    builds_on: [spectrum, path-length]\n", "'path-length' is not introduced before"),
    # a hint ladder that only names a concept: the equation and worked-example tiers are missing
    (CH1, "      equation: wien-peak\n      worked_example: band-share-sum\n", "", "climbs all four tiers"),
    # a ladder without a first step
    (CH1, "      first_step: Test-fire one glow-colour, note its reach, then test-fire the other.\n", "",
     "ends with the first step"),
    # the equation tier must be an equation the puzzle needs
    (CH1, "      equation: wien-peak\n      worked_example: band-share-sum\n",
     "      equation: beer-lambert\n      worked_example: band-share-sum\n", "must be an equation this puzzle needs"),
    # an estimate without a method
    (CH1, "    method: {kind: slice_table, args: {temperature_k: 305.0, from_um: 1.0, to_um: 20.0, step_um: 1.0}}\n", "",
     "an estimate gives the player a method"),
    (CH1, "from_um: 1.0, to_um: 20.0, step_um: 1.0}}", "from_um: 1.0, to_um: 20.5, step_um: 1.0}}", "whole number of slices"),
    (CH2, "    method: {kind: page_plot, args: {plot: pd}}", "    method: {kind: page_plot, args: {plot: heatmap}}", "a page plot takes plot"),
    # a puzzle teaches an unknown concept
    (CH1, "    teaches: [band-preset, detection-range]\n", "    teaches: [band-preset, telepathy]\n", "unknown concept 'telepathy'"),
    # a puzzle with no teaches
    (CH1, "    teaches: [band-preset, detection-range]\n", "    teaches: []\n", "names at least one concept"),
    # the Prologue may not grade, or end in a Proving; chapters may not be ungraded
    (CH0, "    graded: false\n    title: \"0.2", "    graded: true\n    title: \"0.2", "every Prologue step is ungraded"),
    (CH1, "  - id: ch1-p2-brightest\n    type: choose\n", "  - id: ch1-p2-brightest\n    type: choose\n    graded: false\n",
     "only Prologue steps are ungraded"),
    (CH0, "  prologue: true\n", "  prologue: false\n", "0 for the Prologue, and only for it"),
    # a lesson placed before a puzzle of another chapter
    (CH1, "    before: ch1-p2-brightest\n", "    before: ch2-p1-thirsty\n", "is not a puzzle of this chapter"),
    # library errors
    (EQ, "    formula: peak_wavelength_um\n", "    formula: peak_wavelength_nm\n", "is not a formula in formulas.py"),
    (EQ, "      given: {temperature_k: 1000.0}\n", "      given: {temp: 1000.0}\n", "give a number for each argument"),
    (EQ, "    concept: peak-wavelength\n", "    concept: peak-colour\n", "unknown concept 'peak-colour'"),
    (CH0, "      - plot: spectrum\n", "      - plot: rainbow\n", "is not a lesson plot"),
]


@pytest.mark.parametrize("rel,old,new,msg", BROKEN, ids=[b[3][:40] for b in BROKEN])
def test_broken_teaching_content_is_refused(tmp_path, rel, old, new, msg):
    d = _copy(tmp_path)
    _edit(d, rel, old, new)
    _c, issues = check(d)
    errs = [i for i in issues if i.level == "error"]
    assert any(msg in e.message for e in errs), f"expected {msg!r}; got:\n" + "\n".join(map(str, errs))
    with pytest.raises(ContentError):
        load_campaign(d)


def test_missing_story_is_refused(tmp_path):
    d = _copy(tmp_path)
    p = d / CH2
    s = p.read_text()
    start = s.index("    story: >\n      Morning fog has settled")
    end = s.index("    teaches: [scattering]\n    method")
    p.write_text(s[:start] + s[end:])
    _c, issues = check(d)
    assert any("missing key 'story'" in i.message and i.file == CH2 for i in issues if i.level == "error")
