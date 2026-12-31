"""Frozen data model of the Wyrmsight campaign: chapters, puzzles, Provings, change requests, lexicon, breeds, regions.

Instances are built and validated by :mod:`irsense.wyrmsight.loader`; nothing here reads files or calls the engine.
Override dictionaries held by these objects are shared, so callers copy before they modify (``copy.deepcopy``).

Numbers the engine must set (requirement values, star thresholds, tolerances, reference answers) are the
:data:`PLACEHOLDER` sentinel until ``irsense wyrmsight freeze`` writes engine-derived values (task 5).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PAGES = ("irst", "imager")
PUZZLE_TYPES = ("choose", "window", "optimize", "diagnose", "estimate", "trade", "map", "proving")
# Types the game design lists but whose grading needs engine work that is not done yet (game doc, "New physics needed").
UNSUPPORTED_TYPES = {"diagnose": "needs the limiting-factor verdict", "map": "needs the 2D design-space sweep"}
PREDICTION_KINDS = ("choice", "direction", "number", "none")   # none: a pure calculation, nothing to predict (UX item 2)
# best_at_step, trend and verdict are decided by running the engine on the design (Chapter 2 work, PLAN.md W51)
RESOLVE_KINDS = ("largest_answer", "nearest_hour", "reference_choice", "best_at_step", "trend", "verdict",
                 # Chapter 3: an answer against a config value, and how a SWaP-C part scales (economy.py)
                 "compare_answer", "swapc_scale")
OPS = (">=", "<=", ">", "<")

# Metric vocabulary (technical doc, "Judge and grading"). scope: "step" is computed for each step's result,
# "puzzle" from several steps, "pure" from the arguments alone (radiometry). Units are what the judge reports.
METRICS: dict[str, dict] = {
    "range_pd90_km": dict(scope="step", pages=("irst", "imager"), unit="km", args=()),
    "range_pd50_km": dict(scope="step", pages=("irst", "imager"), unit="km", args=()),
    "range_pd90_cum_km": dict(scope="step", pages=("irst",), unit="km", args=()),
    "snr_at_km": dict(scope="step", pages=("irst", "imager"), unit="", args=("at_km",)),
    "well_fill_max": dict(scope="step", pages=("imager",), unit="", args=()),
    "background_fill_max": dict(scope="step", pages=("irst",), unit="", args=()),   # the cup filled by the background alone
    "false_alarms_per_hour": dict(scope="step", pages=("irst",), unit="/h", args=()),
    "revisit_s": dict(scope="step", pages=("irst",), unit="s", args=()),
    # answer metrics (estimate and window puzzles)
    "band_emission_fraction": dict(scope="pure", pages=("irst", "imager"), unit="",
                                   args=("lambda_min_um", "lambda_max_um", "temperature_k")),
    "peak_wavelength_um": dict(scope="pure", pages=("irst", "imager"), unit="µm", args=("temperature_k",)),
    "range_pd90_ratio": dict(scope="puzzle", pages=("irst", "imager"), unit="", args=("num", "den")),
    "crossover_hours": dict(scope="step", pages=("imager",), unit="h", args=()),
    "airy_diameter_um": dict(scope="pure", pages=("irst", "imager"), unit="µm", args=("wavelength_um", "f_number")),
    # Chapter 4 (4.1): how long a steady charge takes to fill the crystal cup
    "fill_time_ms": dict(scope="pure", pages=("irst", "imager"), unit="ms", args=("full_well_e", "e_per_ms")),
}
REQUIREMENT_METRICS = ("range_pd90_km", "range_pd50_km", "range_pd90_cum_km", "snr_at_km", "well_fill_max", "background_fill_max",
                       "false_alarms_per_hour", "revisit_s")
ANSWER_KINDS = ("number", "interval")
# Game rule for interval answers of crossover hours (PLAN.md W34): an interval passes when it holds one of the
# engine's crossover hours (widened by the answer's abs tolerance) and is no wider than this.
WINDOW_MAX_H = 3.0

# How `irsense wyrmsight freeze` turns engine runs into a requirement value (PLAN.md W32). Authoring rules, not physics.
SOLVE_RULES = ("split", "at", "reference")

# Teaching (Zach's teaching principles, PLAN.md W25-W29).
SUPPORT_KINDS = ("card", "derivation", "worked_example")       # how an equation a puzzle needs is given to the player
HINT_TIERS = ("nudge", "equation", "worked_example", "first_step")   # the hint ladder, in the order it is climbed
METHOD_KINDS = ("slice_table", "spectrum_plot", "page_plot",    # how an estimate is reached (principle 4)
                "spec_sheet")                                    # the glass's data sheet: config values to work from
# Engine numbers a spec sheet row may show instead of a config value (Chapter 4): name -> unit. Checked against the
# engine by tests/wyrmsight/test_content.py, so the sheet never disagrees with the simulator.
SHEET_OUTPUTS = {"background_e_per_ms": "e⁻/ms"}
LESSON_SECTION_KINDS = ("text", "plot", "equation", "derivation")
LESSON_PLOTS = ("spectrum",)                                    # plots a lesson can show (served by formulas.py)

# Plot ids per page. Imager: the explorer's plot ids (the explain.py keys). IRST: the panels of web/src/Irst.tsx,
# named after their components in web/src/plots/IrstPlots.tsx (tests/wyrmsight/test_content.py checks both).
PLOT_IDS = {
    "imager": ("pd", "budget", "spectra", "diurnal", "mtf", "noise", "geometry", "image"),
    "irst": ("pd", "budget", "far", "cum", "spectrum", "scan", "image", "shootout"),
}


class _Placeholder:
    """A value that ``solve``/``freeze`` must set from engine runs; never graded."""
    _inst = None

    def __new__(cls):
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __repr__(self) -> str:
        return "PLACEHOLDER"

    def __reduce__(self):
        return (_Placeholder, ())


PLACEHOLDER = _Placeholder()
PLACEHOLDER_TOKEN = "PLACEHOLDER"


def is_placeholder(v: Any) -> bool:
    return v is PLACEHOLDER


@dataclass(frozen=True)
class Text:
    """Player-facing text: inline, or read from ``data/story/<story>.md``."""
    text: str
    story: str | None = None


@dataclass(frozen=True)
class Unlocked:
    """A control the player may change. Exactly one of ``key`` (a page schema key) or ``preset`` (a preset family)."""
    key: str | None = None
    preset: str | None = None
    choices: tuple | None = None          # allowed values: preset names, or enum values of ``key``
    min: float | None = None              # puzzle limits, inside the schema's hard limits
    max: float | None = None

    @property
    def id(self) -> str:
        return self.key or self.preset


@dataclass(frozen=True)
class Step:
    """A condition every candidate is judged under: ``uses`` (breeds, regions) then ``overrides`` (resolved)."""
    label: str
    uses: tuple[str, ...]
    overrides: dict


@dataclass(frozen=True)
class Reason:
    """A reason the player may give for a prediction ("What makes you think so?"). ``note`` says what the working
    shows about it; it is shown once the estimate holds, like the right prediction (UX item 2)."""
    id: str
    text: Text
    note: Text


@dataclass(frozen=True)
class Prediction:
    kind: str
    prompt: Text
    choices: tuple | None = None
    unit: str | None = None
    resolve: dict | None = None      # how the engine decides the correct choice: {kind: largest_answer, map: {choice: answer id}}
    reasons: tuple = ()              # Reason options; the player may also write their own line


@dataclass(frozen=True)
class Tolerance:
    rel: Any = None        # relative tolerance, |x - ref| <= rel |ref|
    abs: Any = None        # absolute tolerance in the metric's unit


@dataclass(frozen=True)
class AnswerItem:
    """One number or interval the player states, graded against the engine's own value of ``metric``."""
    id: str
    kind: str
    metric: str
    prompt: Text
    tolerance: Tolerance
    args: dict = field(default_factory=dict)
    step: str | None = None
    unit: str | None = None


@dataclass(frozen=True)
class Requirement:
    metric: str
    op: str
    value: Any                  # float or PLACEHOLDER
    args: dict = field(default_factory=dict)
    steps: tuple[str, ...] | None = None     # None: every step


@dataclass(frozen=True)
class Stars:
    margin: Any = None          # (1, 2, 3 stars) thresholds on value / required, or PLACEHOLDER, or None
    thrift: Any = None          # (1, 2, 3 stars) falling cut-offs on spend / chapter budget (economy.thrift), or None


@dataclass(frozen=True)
class Misconception:
    id: str
    text: Text
    when: Any = None            # the prediction value it answers; None: shown on any wrong prediction


@dataclass(frozen=True)
class Debrief:
    explain: tuple[str, ...] = ()
    misconceptions: tuple[Misconception, ...] = ()


@dataclass(frozen=True)
class FairnessTest:
    reference_solution: dict | None = None    # candidate: unlocked id -> value (values may be PLACEHOLDER)
    must_fail: tuple[dict, ...] = ()


@dataclass(frozen=True)
class Concept:
    id: str
    name: str
    text: Text


@dataclass(frozen=True)
class DerivationStep:
    """One small step of a "work it through" sequence: what to do, and the one calculation it takes."""
    text: Text
    calc: str | None = None      # LaTeX of the step's calculation


@dataclass(frozen=True)
class WorkedExample:
    """The equation used once with numbers other than the puzzle's; the result is computed by ``formula`` on display."""
    given: dict                  # formula argument -> value
    text: Text


@dataclass(frozen=True)
class Equation:
    id: str
    name: str
    concept: str                 # the concept it belongs to (must be taught before a puzzle needs it)
    formula: str                 # a formulas.FORMULAS id
    latex: str
    plain: str                   # the same equation in plain text (for screen readers and text-only views)
    symbols: tuple[tuple[str, str], ...]     # (symbol, meaning)
    card: Text | None = None
    derivation: tuple[DerivationStep, ...] = ()
    worked_example: WorkedExample | None = None

    def supports(self) -> tuple[str, ...]:
        """The support kinds this equation can give."""
        return tuple(k for k, v in (("card", self.card), ("derivation", self.derivation),
                                    ("worked_example", self.worked_example)) if v)


@dataclass(frozen=True)
class HintLadder:
    """Hints in the order they are climbed: a nudge, an equation's card, a worked example with other numbers, then
    the first step of this problem. ``equation`` and ``worked_example`` name equations the puzzle needs."""
    nudge: Text | None = None
    equation: str | None = None
    worked_example: str | None = None
    first_step: Text | None = None

    def tiers(self) -> tuple[str, ...]:
        return tuple(t for t in HINT_TIERS if getattr(self, t) is not None)

    def __len__(self) -> int:
        return len(self.tiers())


@dataclass(frozen=True)
class Method:
    """What the player reasons from when estimating: a slice table, the spectrum plot, or one of the page's plots."""
    kind: str
    args: dict = field(default_factory=dict)


@dataclass(frozen=True)
class LessonSection:
    kind: str                    # LESSON_SECTION_KINDS
    text: Text | None = None     # kind "text"
    ref: str | None = None       # kind "plot": a LESSON_PLOTS id; "equation"/"derivation": an equation id
    args: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Lesson:
    """A short story-led lesson that introduces a concept before the first puzzle that needs it. Not graded."""
    id: str
    chapter: int
    title: str
    mentor: str
    story: Text
    teaches: tuple[str, ...]
    builds_on: tuple[str, ...]
    sections: tuple[LessonSection, ...]
    before: str                  # the puzzle it comes before
    source: str


@dataclass(frozen=True)
class Handoff:
    """A closing word after a step, told by the step's mentor, before the player moves on. Only the Prologue's last
    step has one: it says why the guild trusts the player with a real glass and names Chapter 1's first task. Story
    only: no numbers, nothing graded."""
    title: str
    story: Text


@dataclass(frozen=True)
class Puzzle:
    id: str
    chapter: int
    type: str
    page: str
    title: str
    mentor: str
    brief: Text
    uses: tuple[str, ...]
    base: dict                  # resolved: uses merged, then the inline base
    unlocked: tuple[Unlocked, ...]
    steps: tuple[Step, ...]
    predict: Prediction
    answer: tuple[AnswerItem, ...]
    requirement: tuple[Requirement, ...]
    stars: Stars
    debrief: Debrief
    locks: tuple[str, ...]
    depends_on: tuple[str, ...]
    reopened_by: tuple[str, ...]
    hints: HintLadder
    test: FairnessTest
    source: str                 # file:line where the puzzle is defined
    story: Text = Text("")      # the opening: who needs the answer and why (principle 5)
    teaches: tuple[str, ...] = ()            # concept ids this puzzle practises
    needs: tuple[str, ...] = ()              # equation ids the player must use
    support: dict = field(default_factory=dict)   # equation id -> tuple of SUPPORT_KINDS given
    method: Method | None = None             # how an estimate is reached
    graded: bool = True                      # False: a guided step (Prologue); checked, no stars, no ledger lock
    solve: dict | None = None                # {rule, ...params, frozen_with}: how freeze sets the requirement
    handoff: Handoff | None = None           # the Prologue's last step only: the Artificer's charge before Chapter 1
    quest: str | None = None                 # the side quest (its chapter id) this belongs to; None: the main campaign

    @property
    def is_proving(self) -> bool:
        return self.type == "proving"

    def unlocked_by_id(self) -> dict[str, Unlocked]:
        return {u.id: u for u in self.unlocked}

    def placeholders(self) -> list[str]:
        """Dotted paths of every value still set to PLACEHOLDER."""
        out = []
        for i, r in enumerate(self.requirement):
            if is_placeholder(r.value):
                out.append(f"requirement[{i}].value")
        if self.solve is not None and is_placeholder(self.solve.get("frozen_with")):
            out.append("solve.frozen_with")
        if is_placeholder(self.stars.margin):
            out.append("stars.margin")
        for a in self.answer:
            for k in ("rel", "abs"):
                if is_placeholder(getattr(a.tolerance, k)):
                    out.append(f"answer.{a.id}.tolerance.{k}")
        cands = [("test.reference_solution", self.test.reference_solution or {})]
        cands += [(f"test.must_fail[{i}]", c) for i, c in enumerate(self.test.must_fail)]
        for where, c in cands:
            out += [f"{where}.{k}" for k, v in c.items() if is_placeholder(v)]
        return out


@dataclass(frozen=True)
class OutroVoice:
    mentor: str
    text: Text


@dataclass(frozen=True)
class Outro:
    """The chapter's closing scene, shown at its end: what the player's work did for the riders. Told by one mentor
    (``story``), then a line from each mentor whose puzzle it pays off. Story only: no numbers, nothing graded."""
    title: str
    mentor: str
    story: Text
    voices: tuple[OutroVoice, ...] = ()


@dataclass(frozen=True)
class Chapter:
    id: str
    number: int
    title: str
    beat: Text
    puzzles: tuple[str, ...]     # in play order, the Proving last
    proving: str
    plots: dict                  # page -> tuple of plot ids unlocked in this chapter
    source: str
    prologue: bool = False       # the Prologue: no Proving, nothing graded
    learning: bool = False       # hints and the working cost no stars, and no margin stars (UX item 4, PLAN.md W48)
    lessons: tuple[str, ...] = ()
    sequence: tuple[tuple[str, str], ...] = ()   # ("lesson" | "puzzle", id) in play order
    economy: bool = False        # design rules, SWaP-C and the carry limit apply (economy.py; Chapter 3 on)
    outro: Outro | None = None   # the closing scene at the chapter's end (not in the Prologue)
    quest_after: str | None = None   # a side quest: the main-campaign Proving whose lock opens it (None: a main chapter)


@dataclass(frozen=True)
class StoryScene:
    """One screen of a story chapter: told by one mentor, then a line from others. No numbers, nothing graded."""
    title: str
    mentor: str
    place: str
    story: Text
    voices: tuple[OutroVoice, ...] = ()


@dataclass(frozen=True)
class StoryChapter:
    """A chapter told as story only, after the last playable one (Chapters 5 to 7). It has no puzzle, lesson or Proving, so
    it is not a :class:`Chapter`: nothing that grades, regrades or walks the play order ever sees it."""
    id: str
    number: int
    title: str
    beat: Text
    scenes: tuple[StoryScene, ...]
    source: str


@dataclass(frozen=True)
class AddSteps:
    proving: str
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class ChangeRequest:
    id: str
    title: str
    on_lock: str                 # puzzle id whose lock fires it (scripted trigger)
    add_steps: tuple[AddSteps, ...]
    reopens: tuple[str, ...]     # candidate decisions (puzzle ids), at most two
    mentors: tuple[str, ...]
    text: Text
    pass_text: Text
    source: str
    patrol_h: float | None = None   # once fired, the boiler carries fuel for this many hours (economy chapters, Chapter 4)


@dataclass(frozen=True)
class LexiconEntry:
    term: str
    real: str
    key: str | None = None       # a schema key of ``page`` (or of either page when page is None)
    preset: str | None = None    # a preset family
    concept: bool = False        # no single key
    output: str | None = None    # an engine output (metric name or result field)
    page: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class Breed:
    id: str
    name: str
    note: str
    overrides: dict              # page -> overrides


@dataclass(frozen=True)
class Region:
    id: str
    name: str
    note: str
    overrides: dict              # page -> overrides


@dataclass(frozen=True)
class Setting:
    """A scenario shared by several puzzles (geometry, the guild's glass): authoring inputs, not results."""
    id: str
    name: str
    note: str
    overrides: dict              # page -> overrides


@dataclass(frozen=True)
class Mentor:
    id: str
    name: str
    role: str


@dataclass(frozen=True)
class Campaign:
    id: str
    version: str
    title: str
    chapters: tuple[Chapter, ...]
    puzzles: dict                # id -> Puzzle, in campaign order
    requests: dict               # id -> ChangeRequest
    mentors: dict                # id -> Mentor
    breeds: dict                 # id -> Breed
    regions: dict                # id -> Region
    lexicon: tuple[LexiconEntry, ...]
    content_hash: str
    concepts: dict = field(default_factory=dict)     # id -> Concept
    equations: dict = field(default_factory=dict)    # id -> Equation
    lessons: dict = field(default_factory=dict)      # id -> Lesson
    settings: dict = field(default_factory=dict)     # id -> Setting
    side_quests: tuple[Chapter, ...] = ()            # optional, off the main order, each with its own instrument

    story_chapters: tuple[StoryChapter, ...] = ()    # told after the last main chapter: scenes only

    def all_chapters(self) -> tuple[Chapter, ...]:
        """The main campaign's chapters, then the side quests (whose numbers start at SIDE_QUEST_FIRST)."""
        return self.chapters + self.side_quests

    def chapter_numbered(self, number: int) -> Chapter | None:
        return next((c for c in self.all_chapters() if c.number == number), None)

    def order_for(self, puzzle: Puzzle) -> list[str]:
        """Graded puzzles, in play order, of the run ``puzzle`` belongs to: the main campaign, or its side quest alone."""
        if puzzle.quest is None:
            return self.puzzle_order()
        return [pid for ch in self.side_quests if ch.id == puzzle.quest for pid in ch.puzzles]

    def puzzle_order(self) -> list[str]:
        """Graded puzzles of the main campaign in play order (side quests are optional, so they are not in it)."""
        return [pid for ch in self.chapters for pid in ch.puzzles if self.puzzles[pid].graded]

    def sequence(self) -> list[tuple[str, str]]:
        """Everything the player meets, in order: ("lesson" | "puzzle", id)."""
        return [item for ch in self.chapters for item in ch.sequence]

    def placeholders(self) -> dict[str, list[str]]:
        return {pid: p.placeholders() for pid, p in self.puzzles.items() if p.placeholders()}


# ----------------------------------------------------------------------------- the player's design (ledger.py)
SIDE_QUEST_FIRST = 101          # side quests are numbered from here, clear of any main chapter number
SAVE_STATES = ("brief", "predict", "design", "testfire", "debrief", "lock", "change_request")


@dataclass(frozen=True)
class LedgerEntry:
    """One locked decision. ``design`` is what the player chose (unlocked id -> value, as in a candidate); ``diff`` is
    the part that persists: the overrides of the puzzle's ``locks`` (a band choice expands to its whole preset block).
    ``result`` and ``provenance`` are a cache and a cross-check, never the record of a grade (technical doc)."""
    seq: int
    puzzle: str
    page: str
    design: dict
    diff: dict
    rationale: str = ""
    prediction: dict | None = None      # {kind, value, correct, reason?: {id, text}}
    result: dict | None = None          # {pass, margin, stars}: cache only
    hints_used: int = 0
    provenance: dict | None = None      # {model_version, schema_version, config_hash}
    supersedes: int | None = None       # seq of the entry this one replaces
    reopened_by: str | None = None      # change request that reopened the decision
    answers: dict | None = None         # the slate answers that passed (estimate puzzles), so a regrade can re-judge them
    quest: str | None = None            # the side quest it belongs to: its design never mixes with the main instrument's


@dataclass(frozen=True)
class SaveGame:
    campaign: dict                      # {id, version, content_hash}
    engine: dict                        # {model_version, schema_version, data_files}
    ledger: tuple[LedgerEntry, ...]
    player: dict = field(default_factory=lambda: {"lens": "guild"})
    position: dict = field(default_factory=dict)      # {chapter, puzzle, state}
    pending_requests: tuple = ()
