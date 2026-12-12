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
PREDICTION_KINDS = ("choice", "direction", "number")
RESOLVE_KINDS = ("largest_answer",)
OPS = (">=", "<=", ">", "<")

# Metric vocabulary (technical doc, "Judge and grading"). scope: "step" is computed for each step's result,
# "puzzle" from several steps, "pure" from the arguments alone (radiometry). Units are what the judge reports.
METRICS: dict[str, dict] = {
    "range_pd90_km": dict(scope="step", pages=("irst", "imager"), unit="km", args=()),
    "range_pd50_km": dict(scope="step", pages=("irst", "imager"), unit="km", args=()),
    "range_pd90_cum_km": dict(scope="step", pages=("irst",), unit="km", args=()),
    "snr_at_km": dict(scope="step", pages=("irst", "imager"), unit="", args=("at_km",)),
    "well_fill_max": dict(scope="step", pages=("imager",), unit="", args=()),
    "false_alarms_per_hour": dict(scope="step", pages=("irst",), unit="/h", args=()),
    "revisit_s": dict(scope="step", pages=("irst",), unit="s", args=()),
    # answer metrics (estimate and window puzzles)
    "band_emission_fraction": dict(scope="pure", pages=("irst", "imager"), unit="",
                                   args=("lambda_min_um", "lambda_max_um", "temperature_k")),
    "range_pd90_ratio": dict(scope="puzzle", pages=("irst", "imager"), unit="", args=("num", "den")),
    "crossover_hours": dict(scope="step", pages=("imager",), unit="h", args=()),
}
REQUIREMENT_METRICS = ("range_pd90_km", "range_pd50_km", "range_pd90_cum_km", "snr_at_km", "well_fill_max",
                       "false_alarms_per_hour", "revisit_s")
ANSWER_KINDS = ("number", "interval")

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
class Prediction:
    kind: str
    prompt: Text
    choices: tuple | None = None
    unit: str | None = None
    resolve: dict | None = None      # how the engine decides the correct choice: {kind: largest_answer, map: {choice: answer id}}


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
    thrift: Any = None          # needs the economy (not in slice one, PLAN.md W11)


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
    hints: tuple[Text, ...]
    test: FairnessTest
    source: str                 # file:line where the puzzle is defined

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
class Chapter:
    id: str
    number: int
    title: str
    beat: Text
    puzzles: tuple[str, ...]     # in play order, the Proving last
    proving: str
    plots: dict                  # page -> tuple of plot ids unlocked in this chapter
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

    def puzzle_order(self) -> list[str]:
        return [pid for ch in self.chapters for pid in ch.puzzles]

    def placeholders(self) -> dict[str, list[str]]:
        return {pid: p.placeholders() for pid, p in self.puzzles.items() if p.placeholders()}


# ----------------------------------------------------------------------------- the player's design (ledger.py)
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
    prediction: dict | None = None      # {kind, value, correct}
    result: dict | None = None          # {pass, margin, stars}: cache only
    hints_used: int = 0
    provenance: dict | None = None      # {model_version, schema_version, config_hash}
    supersedes: int | None = None       # seq of the entry this one replaces
    reopened_by: str | None = None      # change request that reopened the decision


@dataclass(frozen=True)
class SaveGame:
    campaign: dict                      # {id, version, content_hash}
    engine: dict                        # {model_version, schema_version, data_files}
    ledger: tuple[LedgerEntry, ...]
    player: dict = field(default_factory=lambda: {"lens": "guild"})
    position: dict = field(default_factory=dict)      # {chapter, puzzle, state}
    pending_requests: tuple = ()
