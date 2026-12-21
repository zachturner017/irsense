"""The judge: turns a candidate design (or a slate answer) into a verdict (technical doc, "Judge and grading").

A pure function of (campaign content, ledger, candidate, answers, prediction, engine version): the same inputs always give
the same verdict. Steps for one puzzle:

1. Refuse to grade anything still ``PLACEHOLDER`` (PLAN.md W16).
2. Replay the ledger to the puzzle's page and apply the puzzle's ``base``; reject a candidate that touches a key outside
   ``unlocked`` or leaves the puzzle's limits; build the config with the page's own validation.
3. Economy design rules (economy.py), in chapters marked ``economy``: the rules set what the engine sees (jitter from
   the gimbal grade, the cold stop, transmission from the element count, the wavefront-error floor) and ``imposed``
   lists them; elsewhere ``imposed`` is empty, so the slice-one chapters keep their frozen grades.
4. Evaluate each step (``irst.evaluate``, or ``engine.evaluate`` and ``headline`` on the imager page).
5. Validity gate: an envelope notice on a requirement-bearing step fails the puzzle ("outside what the model was built
   for"). Only envelope notices count (``validity.check``, renamed for the IRST page), not the IRST page's standing
   assumption tags (PLAN.md W5).
6. Check every requirement on every step it names; a ``beyond`` range is a lower bound and a ``never`` range an upper
   bound (the shortest range), and a requirement passes only if it holds over that whole interval (the rule
   ``guided.check`` uses). The margin is the worst ratio of achieved to required.
7. Grade slate answers against the engine's own number with the puzzle's tolerance. In an economy chapter, price the
   design in SWaP-C and hold its weight against the drake's carry limit (a design over it fails).
8. Stars: margin from the puzzle's thresholds; insight from the prediction and hints (a game rule, see :func:`insight_stars`).
9. Debrief: the misconception text matching a wrong prediction, explainer keys, the engine's working for answers.

The stage attribution for the debrief is computed separately (:func:`attribution`), after the verdict, because an
atmosphere change takes longer than the verdict's two-second budget.
"""
from __future__ import annotations

import copy
import math

import numpy as np

from .. import __version__
from ..cache import stable_hash
from ..guided import merge
from ..radiometry import SIGMA
from . import model as M
from .formulas import (BAND_FRACTION_STEP_CM, airy_diameter_um, airy_factor, band_emission_fraction, fill_time_ms,  # noqa: F401
                       peak_wavelength_um, wien_constant_um_k)
from .ledger import Ledger
from .loader import candidate_overrides, candidate_problems, page_config



class JudgeError(ValueError):
    """The request cannot be graded (an illegal move, a placeholder, or content the engine cannot evaluate)."""


# ----------------------------------------------------------------------------- the economy (Chapter 3 on)
def economy_on(campaign: M.Campaign, puzzle: M.Puzzle) -> bool:
    ch = next((c for c in campaign.chapters if c.number == puzzle.chapter), None)
    return bool(ch is not None and ch.economy)


def drake_of(puzzle: M.Puzzle) -> str | None:
    """The drake that carries the glass: the puzzle's mount:<id> when it hunts another breed (Chapter 4's Ember wyrm),
    otherwise the breed it flies."""
    for prefix in ("mount:", "breed:"):
        d = next((u.split(":", 1)[1] for u in puzzle.uses if u.startswith(prefix)), None)
        if d is not None:
            return d
    return None


def engine_config(campaign: M.Campaign, puzzle: M.Puzzle, overrides: dict):
    """The validated config the engine runs, and the design rules it imposed (none outside economy chapters)."""
    if not economy_on(campaign, puzzle):
        return page_config(puzzle.page, overrides), []
    from .economy import apply_rules
    ov, imposed = apply_rules(puzzle.page, overrides)
    return page_config(puzzle.page, ov), imposed


def patrol_hours(campaign: M.Campaign, ledger: Ledger | None) -> float:
    """Hours of fuel the boiler carries: the longest patrol of the change requests the ledger has fired (0 before any)."""
    if ledger is None:
        return 0.0
    locked = {e.puzzle for e in ledger.entries}
    return max((r.patrol_h for r in campaign.requests.values() if r.patrol_h and r.on_lock in locked), default=0.0)


def swapc_of(campaign: M.Campaign, puzzle: M.Puzzle, overrides: dict, ledger: Ledger | None = None) -> tuple[dict | None, dict | None]:
    """SWaP-C of the design and its carry check, or (None, None) outside economy chapters. Game layer, not physics.
    With ``ledger``, the fuel of any long patrol it has fired is weighed too (Chapter 4)."""
    if not economy_on(campaign, puzzle) or not puzzle.steps:      # a calculation flies nothing
        return None, None
    from .economy import carry_check, price
    sw = price(puzzle.page, overrides, patrol_h=patrol_hours(campaign, ledger))
    drake = drake_of(puzzle)
    return sw, (carry_check(sw["weight_kg"], drake) if drake else None)


def step_config(campaign: M.Campaign, puzzle: M.Puzzle, overrides: dict, step_overrides: dict):
    return engine_config(campaign, puzzle, merge(overrides, step_overrides))[0]


# ----------------------------------------------------------------------------- engine numbers
def _interp_log(r, y, at_km):
    r, y = np.asarray(r, float), np.asarray(y, float)
    ok = np.isfinite(y)
    r, y = r[ok], y[ok]
    if r.size == 0 or not (r[0] <= at_km <= r[-1]):
        raise JudgeError(f"{at_km} km is outside the step's range sweep")
    return float(np.interp(np.log(at_km), np.log(r), y))


def evaluate_step(page: str, cfg) -> dict:
    """Engine metrics of one step: range crossings with their status, plus the page's other metrics."""
    if page == "irst":
        from .. import irst, validity
        r = irst.evaluate(cfg)
        h = r["headline"]
        notices = irst._irst_notices(validity.check(irst.to_imager_config(cfg)))
        wf = np.asarray(r["well_fill_bg"], float)       # the background alone: when it overflows the frame is blank (C4-1)
        return dict(ranges_km=list(r["ranges_km"]), snr=list(r["snr"]),
                    background_fill_max=float(np.nanmax(wf)) if np.isfinite(wf).any() else None,
                    pd=[None if not np.isfinite(x) else float(x) for x in np.asarray(r["pd"], float)], range_pd90_km=h["r90"], range_pd50_km=h["r50"],
                    range_pd90_cum_km=h["r90_cum"], false_alarms_per_hour=h["far_check_per_hour"],
                    revisit_s=r["scan"]["revisit_s"], envelope_notices=notices)
    from .. import engine, validity
    res = engine.evaluate(cfg)
    h = engine.headline(res)
    wf = np.asarray(res["well_fill"], float)
    return dict(ranges_km=[float(x) for x in res.range_km], snr=[None if not np.isfinite(x) else float(x) for x in res["snr"]],
                range_pd90_km=h["range_pd90"], range_pd50_km=h["range_pd50"],
                well_fill_max=float(np.nanmax(wf)) if np.isfinite(wf).any() else None,
                crossover_hours=[float(x) for x in engine.diurnal(cfg)["crossover_hours"]],
                envelope_notices=validity.check(cfg) + validity.result_notices(res))


def _interval(metric: str, value, step: dict) -> tuple[float, float] | None:
    """What a step's metric is known to lie in: a range crossing's status widens it to a bound."""
    if metric in ("range_pd90_km", "range_pd50_km", "range_pd90_cum_km"):
        if value["status"] == "within":
            return (value["value_km"], value["value_km"])
        if value["status"] == "beyond":
            return (value["value_km"], math.inf)
        return (0.0, float(step["ranges_km"][0]))          # never: Pd < level already at the shortest range
    return None if value is None else (float(value), float(value))


def _metric(metric: str, args: dict, step: dict):
    if metric == "snr_at_km":
        snr = [np.nan if v is None else v for v in step["snr"]]
        return _interp_log(step["ranges_km"], snr, float(args["at_km"]))
    if metric not in step:
        raise JudgeError(f"{metric} is not available on this page")
    return step[metric]


def _holds(op: str, iv: tuple[float, float], req: float) -> bool:
    lo, hi = iv
    return {">=": lo >= req, ">": lo > req, "<=": hi <= req, "<": hi < req}[op]


def _ratio(op: str, iv: tuple[float, float], req: float) -> float:
    """Achieved over required in the requirement's direction (worst end of the interval); > 1 means room to spare."""
    lo, hi = iv
    if op in (">=", ">"):
        return lo / req if req else math.inf
    return req / hi if hi > 0 else math.inf


# ----------------------------------------------------------------------------- stars and predictions
def margin_stars(thresholds, margin: float | None) -> int:
    if thresholds is None or margin is None:
        return 0
    return sum(margin >= t for t in thresholds)


def insight_stars(prediction_correct: bool | None, hints_used: int, learning: bool = False) -> int:
    """Game rule (not physics): one star for finishing, one for a correct prediction, one for using no hints. In a
    learning chapter hints and the working are free, so the third star is always earned (UX item 4, PLAN.md W48)."""
    return 1 + int(bool(prediction_correct)) + int(learning or hints_used == 0)


def is_learning(campaign: M.Campaign, puzzle: M.Puzzle) -> bool:
    """The Prologue and the chapters marked ``learning``: nothing a learner does to learn costs a star there."""
    ch = next((c for c in campaign.chapters if c.number == puzzle.chapter), None)
    return ch is not None and (ch.prologue or ch.learning)


# The stars rule, shown once before the first puzzle that gives stars and before stars for hints first apply.
STARS_NOTE = ("Each locked decision earns up to three stars: one for finishing, one for a right prediction and one for "
              "solving it without hints. In the Prologue and Chapter 1, hints and the working are free: ask for them as "
              "often as you like.")
STARS_LATER_NOTE = ("From this chapter on, hints count: the third star is for solving a decision without hints or the "
                    "working. Asking for them is still allowed, and never stops you finishing.")


def stars_note(campaign: M.Campaign, puzzle: M.Puzzle) -> str | None:
    """The stars rule for the first graded puzzle, and the hint rule for the first graded puzzle outside a learning
    chapter (the brief shows it before the player starts)."""
    order = [campaign.puzzles[p] for p in campaign.puzzle_order() if campaign.puzzles[p].graded]
    if order and order[0].id == puzzle.id:
        return STARS_NOTE
    later = next((p for p in order if not is_learning(campaign, p)), None)
    return STARS_LATER_NOTE if later is not None and later.id == puzzle.id else None


def resolve_prediction(puzzle: M.Puzzle, answers_ref: dict) -> str | None:
    """The correct prediction choice, decided by engine numbers (``predict.resolve``), or None when not resolvable.
    ``nearest_hour`` may make several choices right; they come back joined by " or " (see :func:`prediction_right`)."""
    r = puzzle.predict.resolve
    if r is None:
        return None
    if r["kind"] == "largest_answer":
        best = max(r["map"].items(), key=lambda kv: answers_ref[kv[1]])
        return best[0]
    if r["kind"] == "reference_choice":
        # the frozen reference design's choice: solve's split rule made it the one choice that passes
        v = (puzzle.test.reference_solution or {}).get(r["control"])
        return None if v is None or M.is_placeholder(v) else str(v)
    if r["kind"] == "nearest_hour":
        hours = answers_ref[r["answer"]]
        if not hours:
            return None
        clock = lambda a, b: min(abs(a - b) % 24.0, 24.0 - abs(a - b) % 24.0)   # noqa: E731
        # every crossover makes its nearest choice right (a day has a morning and an evening crossing)
        right = {min(r["hours"].items(), key=lambda kv: clock(kv[1], h))[0] for h in hours}
        return " or ".join(c for c in r["hours"] if c in right)
    return None


def _reach_interval(st: dict) -> tuple[float, float]:
    return _interval("range_pd90_km", st["range_pd90_km"], st)


def resolve_by_engine(campaign: M.Campaign, ledger: Ledger, puzzle: M.Puzzle, overrides_for, passed: bool) -> str | None:
    """The kinds decided by running the engine (PLAN.md W51); None when the engine cannot tell (overlapping bounds).

    ``overrides_for(candidate)`` gives the page overrides for a design: the ledger, the puzzle's base, then the design.
    """
    r = puzzle.predict.resolve
    if r["kind"] == "verdict":
        return r["pass"] if passed else r["fail"]
    if r["kind"] == "best_at_step":
        step = next((s for s in puzzle.steps if s.label == r["step"]), None)
        if step is None:
            return None
        u = next(x for x in puzzle.unlocked if x.id == r["control"])
        reach = {c: _reach_interval(evaluate_step(puzzle.page, step_config(campaign, puzzle, overrides_for({u.id: c}), step.overrides)))
                 for c in u.choices}
        best = max(reach, key=lambda c: reach[c][0])
        # a winner only when its worst case beats every other choice's best case
        return best if all(reach[best][0] > iv[1] for c, iv in reach.items() if c != best) else None
    if r["kind"] == "swapc_scale":
        from .economy import price
        u = next(x for x in puzzle.unlocked if x.id == r["control"])
        w = [price(puzzle.page, overrides_for({u.id: v}))["parts"][r["part"]]["weight_kg"] for v in (r["at"], r["at"] * r["factor"])]
        if not w[0] > 0:
            return None
        ratio = w[1] / w[0]
        return min(r["map"], key=lambda c: abs(math.log(r["map"][c] / ratio)))
    if r["kind"] == "trend":
        u = next(x for x in puzzle.unlocked if x.id == r["control"])
        step = puzzle.steps[0]
        def at(v):
            st = evaluate_step(puzzle.page, step_config(campaign, puzzle, overrides_for({u.id: v}), step.overrides))
            return _reach_interval(st)[0] if r.get("metric", "range_pd90_km") == "range_pd90_km" else float(st[r["metric"]])
        lo, hi = at(u.min), at(u.max)
        if hi > lo * (1 + r["same_within"]):
            return "up"
        if hi < lo * (1 - r["same_within"]):
            return "down"
        return "about the same"
    return None


def prediction_right(puzzle: M.Puzzle, prediction, correct: str) -> bool:
    if puzzle.predict.resolve and puzzle.predict.resolve["kind"] == "nearest_hour":
        return prediction in correct.split(" or ")
    return prediction == correct


# ----------------------------------------------------------------------------- the verdict
def puzzle_config(campaign: M.Campaign, ledger: Ledger, puzzle: M.Puzzle, candidate: dict | None = None) -> dict:
    """Overrides of the design under test: ledger replay, then the puzzle's base, then the candidate."""
    ov = merge(ledger.overrides(puzzle.page), copy.deepcopy(puzzle.base))
    return merge(ov, candidate_overrides(puzzle, candidate or {}))


def _check_gradeable(puzzle: M.Puzzle) -> None:
    ph = [p for p in puzzle.placeholders() if not p.startswith("test.")]
    if ph:
        raise JudgeError(f"{puzzle.id} cannot be graded yet: {', '.join(ph)} still PLACEHOLDER (set by solve/freeze)")


def judge(campaign: M.Campaign, ledger: Ledger, puzzle_id: str, *, candidate: dict | None = None,
          answers: dict | None = None, prediction=None, hints_used: int = 0, extra_steps: tuple = (),
          show_working: bool = False, reason: dict | None = None) -> dict:
    """Verdict for ``puzzle_id``. ``answers`` maps answer ids to the player's numbers (an interval is [lo, hi]);
    ``prediction`` is the player's committed prediction; ``extra_steps`` are steps a change request added.
    ``reason`` is why the player predicted it: ``{id?: a predict.reasons id, text?: their own line}`` (UX item 2); it
    never changes the grade, and its note comes back only once the estimate holds.
    ``show_working``: the player asked to see the working after a miss (principle 7). It reveals the engine's numbers
    and working, and charges the whole hint ladder (PLAN.md W28), so ``hints_used`` must be at least its length."""
    puzzle = campaign.puzzles.get(puzzle_id)
    if puzzle is None:
        raise JudgeError(f"unknown puzzle {puzzle_id!r}")
    _check_gradeable(puzzle)
    candidate = dict(candidate or {})
    answers = dict(answers or {})
    probs = candidate_problems(puzzle, candidate) + [f"{k} is a placeholder" for k, v in candidate.items() if M.is_placeholder(v)]
    if probs:
        raise JudgeError("; ".join(probs))
    if not isinstance(hints_used, int) or hints_used < 0:
        raise JudgeError("hints_used must be a non-negative integer")
    if not isinstance(show_working, bool):
        raise JudgeError("show_working must be true or false")
    if show_working and puzzle.graded and hints_used < len(puzzle.hints):
        raise JudgeError(f"seeing the working uses the whole hint ladder: hints_used must be at least {len(puzzle.hints)}")
    if puzzle.graded:
        _check_prediction(puzzle, prediction)
        reason = _check_reason(puzzle, reason)
    elif prediction is not None or reason is not None:
        raise JudgeError(f"{puzzle.id} is a guided step: it takes no prediction")

    overrides = puzzle_config(campaign, ledger, puzzle, candidate)
    try:
        cfg, imposed = engine_config(campaign, puzzle, overrides)
    except (ValueError, TypeError, KeyError) as e:
        raise JudgeError(f"the design is not a valid {puzzle.page} configuration: {e}") from None
    swapc, carry = swapc_of(campaign, puzzle, overrides, ledger)

    steps = tuple(puzzle.steps) + tuple(extra_steps)
    need_steps = bool(puzzle.requirement) or any(M.METRICS[a.metric]["scope"] != "pure" for a in puzzle.answer)
    step_results: dict[str, dict] = {}
    if need_steps:
        for s in steps:
            step_results[s.label] = evaluate_step(puzzle.page, step_config(campaign, puzzle, overrides, s.overrides))

    # requirements and the validity gate
    req_out, gate, margin = [], [], None
    for r in puzzle.requirement:
        labels = r.steps or tuple(s.label for s in steps)
        for label in labels:
            st = step_results[label]
            for n in st["envelope_notices"]:
                gate.append(dict(step=label, keys=n["keys"], reason=n["reason"]))
            value = _metric(r.metric, r.args, st)
            iv = _interval(r.metric, value, st)
            ok = iv is not None and _holds(r.op, iv, r.value)
            ratio = _ratio(r.op, iv, r.value) if iv is not None else 0.0
            margin = ratio if margin is None else min(margin, ratio)
            req_out.append(dict(metric=r.metric, op=r.op, required=r.value, step=label, value=value, passed=bool(ok),
                                ratio=ratio))

    # slate answers
    ans_out, ref = [], {}
    for a in puzzle.answer:
        ref[a.id] = _answer_reference(a, step_results)
    for a in puzzle.answer:
        given = answers.get(a.id)
        ok, err = _answer_ok(a, given, ref[a.id])
        ans_out.append(dict(id=a.id, metric=a.metric, given=given, passed=ok,
                            off=None if ok or err is None else ("high" if err > 0 else "low"),
                            slip=None if ok or given is None else slip(puzzle, a, given, ref),
                            tolerance={k: v for k, v in (("rel", a.tolerance.rel), ("abs", a.tolerance.abs)) if v is not None}))
    all_answers_ok = all(a["passed"] for a in ans_out)
    # graded puzzles reveal the engine's number and working once every answer is within tolerance (until then the
    # slate says only which way an answer is off, so a retry is still an estimate); a guided step always shows them,
    # so a wrong answer teaches (principle 7, PLAN.md W26); a graded puzzle shows them after a miss when the player
    # asks, at the cost of the whole hint ladder (PLAN.md W28)
    reveal = all_answers_ok or not puzzle.graded or show_working
    for a, out in zip(puzzle.answer, ans_out):
        out["reference"] = ref[a.id] if reveal else None
        out["working"] = _working(a, ref[a.id], step_results) if reveal else None
    unknown = set(answers) - {a.id for a in puzzle.answer}
    if unknown:
        raise JudgeError(f"unknown answer ids: {sorted(unknown)}")

    passed = all(r["passed"] for r in req_out) and all_answers_ok and not gate and (carry is None or carry["passed"])
    rk = puzzle.predict.resolve["kind"] if puzzle.predict.resolve else None
    if rk == "compare_answer":
        r = puzzle.predict.resolve
        sect, _, name = r["than"].partition(".")
        than = float(getattr(getattr(cfg, sect), name))
        correct_choice = r["below"] if ref[r["answer"]] < than else r["above"]
    elif rk in ("best_at_step", "trend", "verdict", "swapc_scale"):
        base_ov = merge(ledger.overrides(puzzle.page), copy.deepcopy(puzzle.base))
        correct_choice = resolve_by_engine(campaign, ledger, puzzle,
                                           lambda cand: merge(copy.deepcopy(base_ov), candidate_overrides(puzzle, cand)), passed)
    else:
        correct_choice = resolve_prediction(puzzle, ref)
    pred_correct = None if correct_choice is None or prediction is None else prediction_right(puzzle, prediction, correct_choice)
    # predict: none has nothing to get wrong, so its prediction star is earned (PLAN.md W46)
    learning = is_learning(campaign, puzzle)
    stars = dict(margin=margin_stars(puzzle.stars.margin, margin) if passed and puzzle.graded and not learning else 0,
                 insight=insight_stars(True if puzzle.predict.kind == "none" else pred_correct, hints_used, learning)
                 if passed and puzzle.graded else 0)
    thrift = None
    if puzzle.stars.thrift is not None and swapc is not None:
        # spend against the chapter's budget (game layer); stars only for a design that passes (W57 closed)
        from .economy import thrift as thrift_of, thrift_stars
        thrift = thrift_of(swapc, puzzle.chapter)
        stars["thrift"] = thrift_stars(puzzle.stars.thrift, thrift["spend"]) if passed and puzzle.graded else 0
    shown = reveal or passed
    # the misconception names the right answer, so it waits with the answer until the estimate holds (W41)
    mis = [dict(id=m.id, text=m.text.text) for m in puzzle.debrief.misconceptions
           if shown and pred_correct is False and (m.when is None or m.when == prediction)]
    cfg_hash = stable_hash(cfg.to_dict())
    return dict(
        puzzle=puzzle.id, page=puzzle.page, passed=bool(passed), margin=margin, stars=stars, requirements=req_out,
        answers=ans_out, validity_gate=gate, imposed=imposed, swapc=swapc, carry=carry,
        thrift=None if thrift is None else dict(thrift, cutoffs=list(puzzle.stars.thrift)),
        prediction=dict(kind=puzzle.predict.kind, value=prediction, correct=pred_correct,
                        answer=correct_choice if shown else None,   # hidden until the estimate holds (task 8)
                        reason=_reason_out(puzzle, reason, shown)),
        debrief=dict(misconceptions=mis, explain=list(puzzle.debrief.explain)),
        steps={k: {m: v for m, v in st.items() if m not in ("snr", "pd", "ranges_km", "envelope_notices")} for k, st in step_results.items()},
        graded=puzzle.graded, learning=learning,
        entry=None if not puzzle.graded else dict(puzzle=puzzle.id, design=candidate, prediction=dict(
                   kind=puzzle.predict.kind, value=prediction, correct=pred_correct, **({"reason": reason} if reason else {})),
                   result=dict(passed=bool(passed), margin=margin, stars=stars), hints_used=hints_used),
        provenance=dict(model_version=__version__, content_hash=campaign.content_hash, config_hash=cfg_hash))


MAX_REASON = 200


def _check_reason(puzzle: M.Puzzle, reason) -> dict | None:
    """``{id?, text?}``, normalised (empty parts dropped); None when no reason was given."""
    if reason is None:
        return None
    if puzzle.predict.kind == "none":
        raise JudgeError(f"{puzzle.id} asks for no prediction, so it takes no reason")
    if not isinstance(reason, dict) or set(reason) - {"id", "text"}:
        raise JudgeError("reason must be an object with id and/or text")
    rid, text = reason.get("id"), reason.get("text")
    if rid is not None and rid not in {r.id for r in puzzle.predict.reasons}:
        raise JudgeError(f"unknown reason {rid!r}")
    if text is not None and (not isinstance(text, str) or len(text) > MAX_REASON):
        raise JudgeError(f"reason text must be a string of at most {MAX_REASON} characters")
    out = {k: v for k, v in (("id", rid), ("text", text.strip() if text else None)) if v}
    return out or None


def _reason_out(puzzle: M.Puzzle, reason: dict | None, shown: bool) -> dict | None:
    if not reason:
        return None
    opt = next((r for r in puzzle.predict.reasons if r.id == reason.get("id")), None)
    return dict(id=reason.get("id"), text=opt.text.text if opt else None, own=reason.get("text"),
                note=opt.note.text if opt and shown else None)


def _check_prediction(puzzle: M.Puzzle, prediction) -> None:
    if puzzle.predict.kind == "none":
        if prediction is not None:
            raise JudgeError(f"{puzzle.id} is a calculation: it takes no prediction")
        return
    if prediction is None:
        raise JudgeError("a prediction is required before the design is judged (predict before you see)")
    p = puzzle.predict
    if p.choices is not None and prediction not in p.choices:
        raise JudgeError(f"prediction {prediction!r} is not one of {list(p.choices)}")
    if p.kind == "number" and (isinstance(prediction, bool) or not isinstance(prediction, (int, float)) or not math.isfinite(prediction)):
        raise JudgeError("a number prediction must be a finite number")


def _answer_reference(a: M.AnswerItem, steps: dict):
    if a.metric == "band_emission_fraction":
        return band_emission_fraction(a.args["lambda_min_um"], a.args["lambda_max_um"], a.args["temperature_k"])
    if a.metric == "peak_wavelength_um":
        return peak_wavelength_um(a.args["temperature_k"])
    if a.metric == "crossover_hours":
        hours = sorted(steps[a.step]["crossover_hours"])
        if not hours:
            raise JudgeError(f"{a.id}: the drake never crosses the background's temperature in this step (content bug)")
        return hours
    if a.metric == "airy_diameter_um":
        return airy_diameter_um(a.args["wavelength_um"], a.args["f_number"])
    if a.metric == "fill_time_ms":
        return fill_time_ms(a.args["full_well_e"], a.args["e_per_ms"])
    if a.metric == "range_pd90_ratio":
        num, den = steps[a.args["num"]]["range_pd90_km"], steps[a.args["den"]]["range_pd90_km"]
        if num["status"] != "within" or den["status"] != "within":
            raise JudgeError(f"{a.id}: both steps need a Pd 0.9 crossing inside the sweep (content bug)")
        return num["value_km"] / den["value_km"]
    raise JudgeError(f"{a.id}: the {a.metric} answer is not implemented yet")


# ----------------------------------------------------------------------------- wrong-answer feedback (UX item 4)
def _um(x: float) -> str:
    return f"{x:g}"


def slip(puzzle: M.Puzzle, a: M.AnswerItem, given, ref: dict) -> str | None:
    """What a wrong band share is made of, read against the puzzle's slice table (as the player sees it, rounded to
    0.01 %): one row, a run of rows that misses or overshoots the band, the other band's share, or a fraction typed
    where a percent was asked. Names the likely slip without giving the right number; None for other answers.
    Feedback only: it never changes the grade."""
    m = puzzle.method
    if a.metric != "band_emission_fraction" or m is None or m.kind != "slice_table" or not isinstance(given, (int, float)):
        return None
    from .formulas import emission_slices
    rows = emission_slices(**{k: float(v) for k, v in m.args.items()})
    shown = [round(r["fraction"] * 100, 2) / 100 for r in rows]
    lo, hi = float(a.args["lambda_min_um"]), float(a.args["lambda_max_um"])
    g = float(given)

    def near(x: float) -> bool:
        return abs(g - x) <= max(0.00015, 0.01 * abs(x))

    band = f"{_um(lo)} to {_um(hi)} µm"
    if near(ref[a.id] / 100):
        return "This looks like the share as a fraction. The slate takes a percent: multiply by 100."
    for o in puzzle.answer:
        if o.id != a.id and o.metric == a.metric and isinstance(ref.get(o.id), (int, float)) and near(ref[o.id]):
            return (f"This is the share for the other band ({_um(o.args['lambda_min_um'])} to {_um(o.args['lambda_max_um'])} µm). "
                    "Check which box is which.")
    # plausible slips stay near the band: rows starting and ending within two slices of its edges
    first = min(range(len(rows)), key=lambda k: abs(rows[k]["lo_um"] - lo))
    last = min(range(len(rows)), key=lambda k: abs(rows[k]["hi_um"] - hi))
    span = range(max(0, first - 2), min(len(rows), last + 3))
    for i in span:
        r = rows[i]
        if near(shown[i]) and not (r["lo_um"] == lo and r["hi_um"] == hi):
            return f"This equals the {_um(r['lo_um'])}–{_um(r['hi_um'])} µm row only. The band runs from {band}: add every slice inside it."
    runs = sorted(((i, j) for i in span for j in span if j > i and abs(i - first) <= 2 and abs(j - last) <= 2),
                  key=lambda ij: abs(ij[0] - first) + abs(ij[1] - last))       # the nearest miss first
    for i, j in runs:
        if (rows[i]["lo_um"], rows[j]["hi_um"]) != (lo, hi) and near(sum(shown[i:j + 1])):
                return (f"This is the {_um(rows[i]['lo_um'])}–{_um(rows[j]['hi_um'])} µm rows added up. The band runs from "
                        f"{band}: check the first and last rows you added.")
    return f"Check which rows you added: the band runs from {band}, so add the slices from {_um(lo)} µm up to {_um(hi)} µm."


def _answer_ok(a: M.AnswerItem, given, ref) -> tuple[bool, float | None]:
    if given is None:
        return False, None
    if a.kind == "interval":
        # game rule (PLAN.md W34): the interval holds an engine crossover hour, widened by the abs tolerance, and is no
        # wider than WINDOW_MAX_H; ``err`` is how far its middle sits from the nearest crossover (sign: late or early)
        if (not isinstance(given, (list, tuple)) or len(given) != 2
                or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in given)
                or not 0 <= given[0] <= given[1] <= 24):
            raise JudgeError(f"answer {a.id} must be [start hour, end hour] within 0-24, start first")
        lo, hi = float(given[0]), float(given[1])
        tol = a.tolerance.abs or 0.0
        mid = (lo + hi) / 2
        nearest = min(ref, key=lambda h: abs(h - mid))
        ok = hi - lo <= M.WINDOW_MAX_H and any(lo - tol <= h <= hi + tol for h in ref)
        return bool(ok), (None if ok else mid - nearest)
    if a.kind != "number" or isinstance(given, bool) or not isinstance(given, (int, float)) or not math.isfinite(given):
        raise JudgeError(f"answer {a.id} must be a finite number")
    err = float(given) - ref
    tol = 0.0
    if a.tolerance.rel is not None:
        tol = max(tol, a.tolerance.rel * abs(ref))
    if a.tolerance.abs is not None:
        tol = max(tol, a.tolerance.abs)
    return bool(abs(err) <= tol), err


def _slice_steps(lo: float, hi: float, T: float) -> list[str]:
    """For a band with whole-micron edges, the same share as a sum of one-micron slices (the table method)."""
    if lo != int(lo) or hi != int(hi) or not 0 < hi - lo <= 20:
        return []
    from .formulas import emission_slices
    rows = emission_slices(T, lo, hi, 1.0)
    terms = " + ".join(f"{r['fraction'] * 100:.2f}" for r in rows)
    return [f"Adding the one-micron slices from the table: {terms} = {sum(r['fraction'] for r in rows) * 100:.2f} %."]


def _working(a: M.AnswerItem, ref: float, steps: dict | None = None) -> dict | None:
    if a.metric == "band_emission_fraction":
        lo, hi, T = a.args["lambda_min_um"], a.args["lambda_max_um"], a.args["temperature_k"]
        return dict(
            equation=r"f = \frac{\int_{\nu_1}^{\nu_2} B_\nu(T)\,d\nu}{\sigma T^4/\pi}",
            steps=[f"Band {lo:g}–{hi:g} µm is {1e4 / hi:.1f}–{1e4 / lo:.1f} cm⁻¹.",
                   f"Planck radiance B_ν(T) at T = {T:g} K integrated over that band (radiometry.planck_nu, Simpson's rule).",
                   f"Total radiance of a blackbody: σT⁴/π = {SIGMA * T ** 4 / math.pi:.2f} W m⁻² sr⁻¹ (Stefan–Boltzmann).",
                   f"Wien peak: {wien_constant_um_k():.1f} µm·K / {T:g} K = {wien_constant_um_k() / T:.2f} µm.",
                   *_slice_steps(lo, hi, T),
                   f"Share in band: {ref * 100:.2f} %."],
            functions=["irsense.radiometry.planck_nu", "irsense.wyrmsight.formulas.band_emission_fraction"])
    if a.metric == "crossover_hours":
        hh = lambda h: f"{int(h):02d}:{round((h % 1) * 60):02d}"   # noqa: E731
        return dict(equation=r"T_{drake}(t) = T_{rock}(t)",
                    steps=["The imager's thermal model follows the drake's skin and the rock through a summer day.",
                           "The drake is hardest to see where the two temperatures cross: the contrast is zero there.",
                           "Crossings: " + ", ".join(hh(h) for h in ref) + " (local solar time).",
                           f"An interval passes if it holds a crossing (give or take {a.tolerance.abs or 0:g} h) and is at "
                           f"most {M.WINDOW_MAX_H:g} h wide."],
                    functions=["irsense.engine.diurnal"])
    if a.metric == "peak_wavelength_um":
        T, b = a.args["temperature_k"], wien_constant_um_k()
        return dict(equation=r"\lambda_{peak} = \frac{b}{T}",
                    steps=[f"b = {b:.1f} µm·K (found from the exact glow curve; it is the same for every T).",
                           f"λ_peak = {b:.1f} µm·K / {T:g} K = {ref:.2f} µm."],
                    functions=["irsense.wyrmsight.formulas.peak_wavelength_um"])
    if a.metric == "airy_diameter_um":
        lam, F = a.args["wavelength_um"], a.args["f_number"]
        return dict(equation=r"d = 2.44\,\lambda\,F_\#",
                    steps=[f"2.44 is twice the first dark ring of the diffraction pattern: {airy_factor():.4f}.",
                           f"d = {airy_factor():.2f} × {lam:g} µm × {F:g} = {ref:.1f} µm."],
                    functions=["irsense.wyrmsight.formulas.airy_diameter_um"])
    if a.metric == "fill_time_ms":
        n, q = a.args["full_well_e"], a.args["e_per_ms"]
        return dict(equation=r"t_{full} = \frac{N_{cup}}{\dot N}",
                    steps=[f"The cup holds {n:,.0f} electrons.",
                           f"The background pours in {q:,.0f} electrons every millisecond.",
                           f"{n:,.0f} ÷ {q:,.0f} per ms = {ref:.2f} ms. Drink any longer and the cup overflows."],
                    functions=["irsense.wyrmsight.formulas.fill_time_ms"])
    if a.metric == "range_pd90_ratio" and steps:
        num, den = steps[a.args["num"]]["range_pd90_km"], steps[a.args["den"]]["range_pd90_km"]
        return dict(equation=r"\frac{R_{90}(\text{%s})}{R_{90}(\text{%s})}" % (a.args["num"], a.args["den"]),
                    steps=[f"The {a.args['den']} curve crosses Pd 0.9 at {den['value_km']:.1f} km.",
                           f"The {a.args['num']} curve crosses Pd 0.9 at {num['value_km']:.1f} km.",
                           f"{num['value_km']:.1f} km ÷ {den['value_km']:.1f} km = {ref:.2f}."],
                    functions=["irsense.irst.evaluate"])
    return None


# ----------------------------------------------------------------------------- debrief attribution (after the verdict)
def attribution(campaign: M.Campaign, ledger: Ledger, puzzle_id: str, candidate: dict | None = None) -> dict:
    """What moved the range from the current locked design to the candidate, by stage, at the puzzle's first step.

    IRST page: :func:`irsense.irst_attribution.attribute`; imager page: :func:`irsense.attribution.attribute`.
    """
    puzzle = campaign.puzzles[puzzle_id]
    if not puzzle.steps:
        return dict(separable=False, reason="this puzzle has no engine step", stages=[])
    step = puzzle.steps[0].overrides
    old = step_config(campaign, puzzle, puzzle_config(campaign, ledger, puzzle), step)
    new = step_config(campaign, puzzle, puzzle_config(campaign, ledger, puzzle, candidate), step)
    if puzzle.page == "irst":
        from ..irst_attribution import attribute
    else:
        from ..attribution import attribute
    return attribute(old, new)


# ----------------------------------------------------------------------------- preview (live plots, no grade)
def preview(campaign: M.Campaign, ledger: Ledger, puzzle_id: str, *, candidate: dict | None = None,
            extra_steps: tuple = ()) -> dict:
    """Engine results for ``candidate`` at each step, for the plots while the player edits: the reach and SNR curves
    and envelope notices, with no requirement, pass or stars (those come only from :func:`judge`). The engine has one
    fidelity, so preview fidelity is full fidelity (PLAN.md W38)."""
    puzzle = campaign.puzzles.get(puzzle_id)
    if puzzle is None:
        raise JudgeError(f"unknown puzzle {puzzle_id!r}")
    candidate = dict(candidate or {})
    probs = candidate_problems(puzzle, candidate) + [f"{k} is a placeholder" for k, v in candidate.items() if M.is_placeholder(v)]
    if probs:
        raise JudgeError("; ".join(probs))
    steps = tuple(puzzle.steps) + tuple(extra_steps)
    if not steps:
        raise JudgeError(f"{puzzle.id} has no engine step to preview")
    overrides = puzzle_config(campaign, ledger, puzzle, candidate)
    out = {}
    for s in steps:
        try:
            cfg = step_config(campaign, puzzle, overrides, s.overrides)
        except (ValueError, TypeError, KeyError) as e:
            raise JudgeError(f"the design is not a valid {puzzle.page} configuration: {e}") from None
        st = evaluate_step(puzzle.page, cfg)
        out[s.label] = dict(ranges_km=st["ranges_km"], snr=st["snr"], range_pd90_km=st["range_pd90_km"], revisit_s=st.get("revisit_s"),
                            range_pd50_km=st["range_pd50_km"],
                            envelope_notices=[dict(keys=n["keys"], reason=n["reason"]) for n in st["envelope_notices"]])
        if "pd" in st:
            out[s.label]["pd"] = st["pd"]                  # the IRST page's probability of detection against range
        if puzzle.page == "imager":
            # the day's skin and background temperatures (the roosting puzzle's plot); cheap, from the engine's model
            from .. import engine
            d = engine.diurnal(cfg)
            out[s.label]["diurnal"] = dict(hours=[float(x) for x in d["hours"]], target_k=[float(x) for x in d["T_tg_K"]],
                                           background_k=[float(x) for x in d["T_bg_K"]],
                                           crossover_hours=[float(x) for x in d["crossover_hours"]], hour=float(d["hour"]))
    swapc, carry = swapc_of(campaign, puzzle, overrides, ledger)
    imposed = engine_config(campaign, puzzle, overrides)[1]
    return dict(puzzle=puzzle.id, page=puzzle.page, steps=out, swapc=swapc, carry=carry, imposed=imposed,
                provenance=dict(model_version=__version__, content_hash=campaign.content_hash))


def step_attribution(campaign: M.Campaign, ledger: Ledger, puzzle_id: str, candidate: dict | None = None,
                     extra_steps: tuple = ()) -> dict:
    """The debrief's "what changed between steps": for the candidate design, the reach at the first step split by stage
    against each later step (for example noon against dusk). One-step puzzles have nothing to compare."""
    puzzle = campaign.puzzles[puzzle_id]
    steps = tuple(puzzle.steps) + tuple(extra_steps)
    if len(steps) < 2:
        return dict(comparisons=[], reason="one step: nothing to compare")
    ov = puzzle_config(campaign, ledger, puzzle, candidate)
    if puzzle.page == "irst":
        from ..irst_attribution import attribute
    else:
        from ..attribution import attribute
    first = step_config(campaign, puzzle, ov, steps[0].overrides)
    comps = []
    for s in steps[1:]:
        a = attribute(first, step_config(campaign, puzzle, ov, s.overrides))
        comps.append(dict(from_step=steps[0].label, to_step=s.label, **a))
    return dict(comparisons=comps)


# ----------------------------------------------------------------------------- warm-up (technical doc, budgets)
def warm(campaign: M.Campaign, chapter: int) -> dict:
    """Evaluate every step of the chapter's graded puzzles at their reference designs, so the engine's stage caches
    are warm before the player's first test-fire (the first evaluation after start-up takes seconds; the rest do
    not). Grades nothing and returns only what it touched."""
    import time
    from .solve import reference_ledger
    t0 = time.perf_counter()
    done = []
    for pid in campaign.puzzle_order():
        p = campaign.puzzles[pid]
        if p.chapter != chapter or not p.steps:
            continue
        try:
            preview(campaign, reference_ledger(campaign, pid), pid, candidate=dict(p.test.reference_solution or {}))
            done.append(pid)
        except Exception:      # noqa: BLE001 - warming is best effort; the real call reports any error
            continue
    return dict(chapter=chapter, puzzles=done, seconds=round(time.perf_counter() - t0, 2))
