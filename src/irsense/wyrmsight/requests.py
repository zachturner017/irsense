"""Change requests: after every lock, check whether the design still passes the Provings it passed, and when one fails,
reopen at most two decisions (technical doc, "Change-request engine").

The ledger is the only state. A scripted request has *fired* once the puzzle it waits on (``on_lock``) has been locked,
so the steps it adds to a Proving are a function of the ledger, and so is everything here: same ledger, same engine
version, same requests.

``after_lock`` runs the algorithm:

1. Fire scripted requests whose ``on_lock`` is the puzzle just locked (its first lock, not a re-lock).
2. Re-run every Proving the ledger holds a passed lock for, with the steps fired requests added. Verdicts are memoized
   on (Proving, config and steps hash, engine version).
3. Collect failures; a Proving that passes produces nothing, except a scripted request that fired now, which reports
   its pass (``pass_text``) so a player who chose well sees why the design holds.
4. Candidates: for a scripted request, the decisions it names in ``reopens``; otherwise the locked decisions that feed
   the failing Proving (the Proving itself, decisions on its page or sharing a section with it, and its
   ``depends_on``). Decisions with nothing unlocked or nothing locked cannot help and are left out.
5. Rank candidates by the best worst-step margin a short sweep of their unlocked controls reaches (every choice, or
   ``SWEEP_POINTS`` values across the puzzle limits), then by recency (the later lock first). A candidate none of
   whose sweep values changes the Proving's design (its key is one the Proving sets itself) is dropped.
6. Build the request: the failing Proving and steps, the attribution of what changed since it passed (the Proving's
   first step at its lock against the failing step now), the top one or two candidates with their previous designs
   to pre-fill, and the mentor for the stage that dominates the attribution.
7. Apply: the API puts the reopened decisions back to design; a re-lock appends a superseding entry and comes back
   to step 2.

Termination: a request reopens at most ``MAX_REOPENS`` decisions, and the same Proving reopens a decision at most
``MAX_REOPENS_PER_PROVING`` times. When no candidate is left the request offers the reference designs of the
exhausted decisions instead (``offer_reference``, with an insight cost); when those are already in place it is
``waived``: reported, nothing reopened, so the loop always ends.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from .. import __version__
from ..cache import stable_hash
from ..guided import merge
from . import model as M
from .judge import JudgeError, drake_of, economy_on, judge, patrol_hours, puzzle_config, step_config
from .ledger import DESIGN_PREFIX, Ledger, LedgerError, shared_part

MAX_REOPENS = 2                 # decisions one request reopens
MAX_REOPENS_PER_PROVING = 2     # times the same Proving may reopen one decision
SWEEP_POINTS = 5                # values per numeric control in the ranking sweep (technical doc: 5 to 7)
MEMO_SIZE = 512

# Which mentor speaks for the stage that dominates the attribution (imager and IRST stage names).
STAGE_MENTOR = {
    "transmission": "weather-scholar", "path": "weather-scholar", "background": "weather-scholar",
    "surface": "old-rider", "source": "old-rider",
    "blur": "lensgrinder",
    "sensor": "alchemist",
    "threshold": "sigil-reader", "clutter": "sigil-reader",
}

_memo: dict = {}


@dataclass(frozen=True)
class Check:
    """A Proving judged against a design: pass, worst-step margin and the failing steps."""
    passed: bool
    margin: float | None
    failing: tuple            # ({step, metric, value, required}, ...)
    worst_step: str | None
    step_ratios: tuple = ()   # ((step, worst ratio of value to requirement), ...)


# ----------------------------------------------------------------------------- what the ledger implies
def fired(campaign: M.Campaign, ledger: Ledger) -> list[M.ChangeRequest]:
    """Scripted requests whose trigger puzzle has been locked."""
    locked = {e.puzzle for e in ledger.entries}
    return [r for r in campaign.requests.values() if r.on_lock in locked]


def added_steps(campaign: M.Campaign, ledger: Ledger, proving_id: str) -> tuple:
    """Steps fired requests add to ``proving_id``, in request order."""
    out: list = []
    for r in fired(campaign, ledger):
        for a in r.add_steps:
            if a.proving == proving_id:
                out += a.steps
    return tuple(out)


def request_proving(campaign: M.Campaign, request_id: str) -> str | None:
    """The Proving a request answers to: ``design:<proving>``, or the Proving a scripted request adds steps to (else
    the first Proving it reopens)."""
    if request_id.startswith(DESIGN_PREFIX):
        return request_id[len(DESIGN_PREFIX):]
    r = campaign.requests.get(request_id)
    if r is None:
        return None
    if r.add_steps:
        return r.add_steps[0].proving
    return next((p for p in r.reopens if campaign.puzzles[p].is_proving), None)


def reopen_count(campaign: M.Campaign, ledger: Ledger, puzzle_id: str, proving_id: str) -> int:
    """How many times requests answering to ``proving_id`` have reopened ``puzzle_id``."""
    return sum(1 for e in ledger.history(puzzle_id)
               if e.reopened_by is not None and request_proving(campaign, e.reopened_by) == proving_id)


# ----------------------------------------------------------------------------- judging a Proving
def stored_prediction(puzzle: M.Puzzle, entry: M.LedgerEntry | None):
    """The prediction stored with the lock (a re-run grades the design, not the prediction)."""
    if puzzle.predict.kind == "none":
        return None
    if entry is not None and entry.prediction and entry.prediction.get("value") is not None:
        return entry.prediction["value"]
    return puzzle.predict.choices[0] if puzzle.predict.choices else 0.0


def check(campaign: M.Campaign, ledger: Ledger, proving_id: str, design: dict | None = None) -> Check:
    """Judge ``proving_id`` against the ledger's design with fired requests' steps added (memoized)."""
    p = campaign.puzzles[proving_id]
    entry = ledger.active_entry(proving_id)
    design = dict(entry.design if design is None and entry is not None else design or {})
    extra = added_steps(campaign, ledger, proving_id)
    key = (proving_id, stable_hash(dict(ov=puzzle_config(campaign, ledger, p, design),
                                        steps=[[s.label, s.overrides] for s in extra],
                                        patrol_h=patrol_hours(campaign, ledger))), __version__)
    hit = _memo.get(key)
    if hit is not None:
        return hit
    v = judge(campaign, ledger, proving_id, candidate=design, prediction=stored_prediction(p, entry), extra_steps=extra)
    failing = tuple(dict(step=r["step"], metric=r["metric"], value=r["value"], required=r["required"])
                    for r in v["requirements"] if not r["passed"])
    failing += tuple(dict(step=g["step"], metric="validity", value=None, required=None, reason=g["reason"])
                     for g in v["validity_gate"])
    worst = min(v["requirements"], key=lambda r: r["ratio"])["step"] if v["requirements"] else None
    ratios: dict = {}
    for r in v["requirements"]:
        ratios[r["step"]] = min(ratios.get(r["step"], r["ratio"]), r["ratio"])
    margin, carry = v["margin"], v.get("carry")
    if carry is not None:
        # the carry limit counts like a requirement here (limit over weight), so ranking a reopen can restore it too
        margin = carry["ratio"] if margin is None else min(margin, carry["ratio"])
        if not carry["passed"]:
            failing += (dict(step=None, metric="carry_kg", value=carry["weight_kg"], required=carry["limit_kg"]),)
    out = Check(passed=v["passed"], margin=margin, failing=failing, worst_step=worst, step_ratios=tuple(ratios.items()))
    if len(_memo) >= MEMO_SIZE:
        _memo.clear()
    _memo[key] = out
    return out


# ----------------------------------------------------------------------------- candidates and ranking
def candidates(campaign: M.Campaign, ledger: Ledger, proving_id: str, request: M.ChangeRequest | None) -> list[str]:
    """Decisions that can affect ``proving_id`` (step 4), in ledger order."""
    p = campaign.puzzles[proving_id]
    if request is not None:
        names = set(request.reopens)
    else:
        names = {proving_id} | set(p.depends_on)
        for e in ledger.active():
            if e.diff and e.quest == p.quest and (e.page == p.page or shared_part(e.diff, p.page)):
                names.add(e.puzzle)
    out = []
    for e in ledger.active():
        q = campaign.puzzles.get(e.puzzle)
        if e.puzzle in names and q is not None and q.unlocked and q.locks:
            out.append(e.puzzle)
    return out


def _sweep_values(u: M.Unlocked) -> list:
    if u.choices:
        return list(u.choices)
    if u.min is None or u.max is None:
        return []
    n = SWEEP_POINTS
    return [u.min + (u.max - u.min) * i / (n - 1) for i in range(n)]


def _with_decision(campaign: M.Campaign, ledger: Ledger, puzzle_id: str, design: dict, request_id: str) -> Ledger:
    """The ledger with ``puzzle_id`` re-locked at ``design`` (a hypothetical reopen)."""
    return ledger.lock(campaign.puzzles[puzzle_id], design, reopened_by=request_id)


def rank(campaign: M.Campaign, ledger: Ledger, proving_id: str, names: list[str], request_id: str) -> list[dict]:
    """Step 5: the best margin each candidate reaches over a short sweep, best first, then the later lock first."""
    out = []
    proving = campaign.puzzles[proving_id]
    base = stable_hash(puzzle_config(campaign, ledger, proving, ledger.active_entry(proving_id).design))
    for pid in names:
        q = campaign.puzzles[pid]
        entry = ledger.active_entry(pid)
        best, moves = None, False
        for u in q.unlocked:
            for val in _sweep_values(u):
                design = dict(entry.design, **{u.id: val})
                try:
                    if pid == proving_id:
                        led, pdesign = ledger, design
                    else:
                        led, pdesign = _with_decision(campaign, ledger, pid, design, request_id), None
                    if stable_hash(puzzle_config(campaign, led, proving, pdesign or led.active_entry(proving_id).design)) == base:
                        continue           # this value does not reach the Proving's design (e.g. a key it sets itself)
                    moves = True
                    c = check(campaign, led, proving_id, pdesign)
                except (JudgeError, LedgerError, ValueError):
                    continue
                m = c.margin if c.margin is not None else 0.0
                if best is None or m > best:
                    best = m
        if not moves:
            continue                       # no value of this decision changes the Proving: reopening it cannot help
        out.append(dict(puzzle=pid, title=q.title, page=q.page, seq=entry.seq, design=copy.deepcopy(entry.design),
                        best_margin=best, best_passes=best is not None and best >= 1.0))
    out.sort(key=lambda c: (-(c["best_margin"] if c["best_margin"] is not None else float("-inf")), -c["seq"]))
    return out


# ----------------------------------------------------------------------------- attribution and mentor
def _attribution(campaign: M.Campaign, ledger: Ledger, proving_id: str, step_label: str) -> dict:
    """What moved the reach from the Proving's first step when it was locked to ``step_label`` now."""
    p = campaign.puzzles[proving_id]
    entry = ledger.active_entry(proving_id)
    then = Ledger(tuple(e for e in ledger.entries if e.seq <= entry.seq))
    steps = {s.label: s for s in tuple(p.steps) + added_steps(campaign, ledger, proving_id)}
    if not p.steps or step_label not in steps:
        return dict(separable=False, reason="no step to compare", stages=[])
    old = step_config(campaign, p, puzzle_config(campaign, then, p, entry.design), p.steps[0].overrides)
    new = step_config(campaign, p, puzzle_config(campaign, ledger, p, entry.design), steps[step_label].overrides)
    if p.page == "irst":
        from ..irst_attribution import attribute
    else:
        from ..attribution import attribute
    a = attribute(old, new)
    a["from"] = dict(step=p.steps[0].label, at_lock=entry.seq)
    a["to"] = dict(step=step_label)
    return a


def _dominant(attr: dict) -> str | None:
    stages = [s for s in attr.get("stages", []) if s.get("changed") and s.get("effect")]
    return max(stages, key=lambda s: abs(s["effect"]))["stage"] if stages else None


def _mentors(campaign: M.Campaign, request: M.ChangeRequest | None, proving: M.Puzzle, stage: str | None) -> list[dict]:
    ids = list(request.mentors) if request is not None else []
    lead = STAGE_MENTOR.get(stage or "")
    if lead in ids:
        ids.remove(lead)
        ids.insert(0, lead)
    elif lead is not None and request is None:
        ids.insert(0, lead)
    if not ids:
        ids = [proving.mentor]
    return [dict(id=m, name=campaign.mentors[m].name, role=campaign.mentors[m].role) for m in ids if m in campaign.mentors]


# ----------------------------------------------------------------------------- building a request
def build(campaign: M.Campaign, ledger: Ledger, proving_id: str, c: Check, request: M.ChangeRequest | None) -> dict:
    """Step 6: one change request for a Proving that fails (or a scripted request's pass report)."""
    proving = campaign.puzzles[proving_id]
    rid = request.id if request is not None else DESIGN_PREFIX + proving_id
    step = c.failing[0]["step"] if c.failing else c.worst_step     # None when only the weight fails: nothing to split
    if c.passed and request is not None:
        # a pass report explains the steps the request added: the hardest of them
        new = {s.label for a in request.add_steps if a.proving == proving_id for s in a.steps}
        hard = [(r, lab) for lab, r in c.step_ratios if lab in new]
        # a request that adds no steps here (the long patrols only weigh the fuel) has no step to explain
        step = min(hard)[1] if hard else (step if new else None)
    attr = _attribution(campaign, ledger, proving_id, step) if step else dict(separable=False, stages=[])
    stage = _dominant(attr)
    out = dict(id=rid, kind="scripted" if request is not None else "design", proving=proving_id,
               proving_title=proving.title, title=request.title if request is not None else f"{proving.title} no longer holds",
               text=request.text.text if request is not None else None,
               passed=c.passed, margin=c.margin, failing=list(c.failing), step=step, attribution=attr,
               dominant_stage=stage, mentors=_mentors(campaign, request, proving, stage),
               reopens=[], exhausted=[], offer_reference=None, waived=False)
    if c.passed:
        out["pass_text"] = request.pass_text.text if request is not None else None
        return out
    names = candidates(campaign, ledger, proving_id, request)
    live = [n for n in names if reopen_count(campaign, ledger, n, proving_id) < MAX_REOPENS_PER_PROVING]
    out["exhausted"] = [n for n in names if n not in live]
    out["reopens"] = rank(campaign, ledger, proving_id, live, rid)[:MAX_REOPENS]
    if not out["reopens"]:
        offer = {}
        for n in out["exhausted"]:
            ref = campaign.puzzles[n].test.reference_solution or {}
            if ref and ledger.active_entry(n).design != ref:
                offer[n] = dict(ref)
        if offer:
            out["offer_reference"] = dict(designs=offer, insight_cost=True)
        else:
            out["waived"] = True
    return out


def after_lock(campaign: M.Campaign, ledger: Ledger, puzzle_id: str) -> list[dict]:
    """Steps 1-6 after ``puzzle_id`` was locked into ``ledger``: the change requests to show, scripted first."""
    if campaign.puzzles[puzzle_id].quest is not None:
        return []             # a side quest's instrument is its own: its locks cannot move a Proving of the main campaign
    out: list[dict] = []
    done: set[str] = set()
    first_lock = len(ledger.history(puzzle_id)) == 1      # a re-lock after a reopen does not fire it again
    for r in campaign.requests.values():
        if r.on_lock != puzzle_id or not first_lock:
            continue
        targets = [a.proving for a in r.add_steps]
        if r.patrol_h:          # a long patrol weighs fuel in every carry check: report on each Proving that has one
            targets += [pid for pid in campaign.puzzle_order() if campaign.puzzles[pid].is_proving
                        and economy_on(campaign, campaign.puzzles[pid]) and drake_of(campaign.puzzles[pid])]
        for proving_id in dict.fromkeys(targets):
            if ledger.active_entry(proving_id) is None:
                continue
            out.append(build(campaign, ledger, proving_id, check(campaign, ledger, proving_id), r))
            done.add(proving_id)
    for pid in campaign.puzzle_order():
        p = campaign.puzzles[pid]
        if not p.is_proving or pid in done or ledger.active_entry(pid) is None:
            continue
        c = check(campaign, ledger, pid)
        if not c.passed:
            out.append(build(campaign, ledger, pid, c, None))
    return out


def pending(requests: list[dict]) -> list[dict]:
    """What the save keeps: requests that reopen something or offer the reference (compact)."""
    return [dict(id=r["id"], proving=r["proving"], reopens=[c["puzzle"] for c in r["reopens"]],
                 offer_reference=r["offer_reference"]) for r in requests
            if not r["passed"] and (r["reopens"] or r["offer_reference"])]
