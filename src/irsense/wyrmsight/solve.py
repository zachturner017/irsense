"""``irsense wyrmsight solve`` and ``freeze``: turn engine runs into a puzzle's requirement value and fairness designs.

The technical doc's authoring workflow: write the puzzle with PLACEHOLDERs, run ``solve`` to see where the pass region
lies, then ``freeze`` writes the values back into the YAML with the model version they came from. How a requirement
value is chosen from the engine's numbers is an authoring rule declared in the puzzle's ``solve:`` block (PLAN.md W32):

``split``      A choice puzzle (one control with choices). Every choice is judged; the requirement is the geometric
               mean of the best and the second-best worst-step values (3 significant figures), so exactly the best
               choice passes. Refused when the two are within 5 %: that is no real decision.
``at``         An optimize puzzle (one numeric control). The control is swept over its puzzle limits; the requirement
               is the worst-step value of the authored ``design`` rounded down to 3 significant figures. The
               reference solution is the lowest (``objective: min``) or highest passing sweep value, and the must-fail
               design the neighbouring sweep value that fails.
``reference``  A Proving with no controls of its own. The requirement is the worst-step value of the reference
               ledger's design, rounded down to 2 significant figures, so the reference design passes. Steps that a
               change request added before the Proving is played count too: it is judged with them (PLAN.md W79). An authored
               ``slack`` (a fraction) is taken off first, to leave room for later chapters' locks (PLAN.md W83).

Values come from the reference ledger: every earlier graded puzzle locked at its reference solution, in play order.
Every requirement-bearing step of the reference and must-fail designs is checked against the validity envelope.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import yaml

from .. import __version__
from . import model as M
from .judge import JudgeError, _holds, _interval, _metric, evaluate_step, puzzle_config, step_config, swapc_of
from .ledger import Ledger
from .requests import added_steps
from .loader import DATA_DIR, load_campaign, page_config
from ..guided import merge

SPLIT_MIN_RATIO = 1.05         # authoring rule: below this the best and second-best choices are too close to split


class SolveError(ValueError):
    pass


def sig_round(x: float, sig: int, mode: str = "nearest") -> float:
    if x == 0 or not math.isfinite(x):
        return x
    e = math.floor(math.log10(abs(x))) - sig + 1
    q = x / 10 ** e
    q = {"nearest": round(q), "down": math.floor(q + 1e-9), "up": math.ceil(q - 1e-9)}[mode]
    return float(f"{q * 10 ** e:.{max(0, -e)}f}")


def reference_ledger(campaign: M.Campaign, upto: str) -> Ledger:
    """Every graded puzzle before ``upto`` in its run (main campaign or side quest) locked at its reference solution (no design for answer-only puzzles)."""
    led = Ledger()
    # a side quest's puzzle starts from an empty ledger: its instrument is the quest's own
    for pid in campaign.order_for(campaign.puzzles[upto]) if upto in campaign.puzzles else []:
        if pid == upto:
            return led
        p = campaign.puzzles[pid]
        ref = p.test.reference_solution or {}
        if any(M.is_placeholder(v) for v in ref.values()):
            raise SolveError(f"{pid} is played before {upto} and is not frozen yet: freeze it first")
        led = led.lock(p, dict(ref), rationale="reference solution", campaign=campaign)
    raise SolveError(f"{upto} is not a graded puzzle")


def candidates(p: M.Puzzle) -> list[dict]:
    if p.solve is None:
        raise SolveError(f"{p.id} has no solve: block")
    rule = p.solve["rule"]
    if rule == "split":
        u = p.unlocked[0]
        return [{u.id: c} for c in u.choices]
    if rule == "at":
        u = p.unlocked[0]
        n = p.solve["points"]
        vals = [sig_round(u.min + (u.max - u.min) * i / (n - 1), 4) for i in range(n)]
        d = p.solve["design"][u.key]
        return [{u.key: v} for v in sorted(set(vals + [float(d)]))]
    return [{}]


def evaluate(campaign: M.Campaign, ledger: Ledger, p: M.Puzzle, candidate: dict) -> dict:
    """Worst-step value of the puzzle's single requirement metric for one design, with the envelope notices."""
    req = p.requirement[0]
    overrides = puzzle_config(campaign, ledger, p, candidate)
    all_steps = tuple(p.steps) + (added_steps(campaign, ledger, p.id) if p.is_proving else ())
    labels = req.steps or tuple(s.label for s in all_steps)
    steps, worst, notices = {}, None, []
    for s in all_steps:
        if s.label not in labels:
            continue
        st = evaluate_step(p.page, step_config(campaign, p, overrides, s.overrides))
        value = _metric(req.metric, req.args, st)
        iv = _interval(req.metric, value, st)
        bound = iv[0] if req.op in (">=", ">") else iv[1]
        steps[s.label] = dict(value=value, bound=bound)
        notices += [dict(step=s.label, reason=n["reason"]) for n in st["envelope_notices"]]
        if worst is None or (bound < worst if req.op in (">=", ">") else bound > worst):
            worst = bound
    # further requirements are fixed authoring values (Chapter 4's "the cup must not overflow"): a design that breaks one
    # is blocked, like one over the carry limit
    broken = []
    for r in p.requirement[1:]:
        for s in all_steps:
            if r.steps and s.label not in r.steps:
                continue
            st = evaluate_step(p.page, step_config(campaign, p, overrides, s.overrides))
            iv = _interval(r.metric, _metric(r.metric, r.args, st), st)
            if iv is None or not _holds(r.op, iv, r.value):
                broken.append(f"{r.metric} {r.op} {r.value:g} at {s.label}")
    carry = swapc_of(campaign, p, overrides, ledger)[1]
    over = bool(carry is not None and not carry["passed"])
    return dict(candidate=candidate, steps=steps, worst=worst, notices=notices, over_carry=over, broken=broken,
                blocked=over or bool(broken), weight_kg=carry["weight_kg"] if carry else None)


def solve(campaign: M.Campaign, pid: str) -> dict:
    p = campaign.puzzles.get(pid)
    if p is None:
        raise SolveError(f"unknown puzzle {pid!r}")
    if p.solve is None or not p.requirement:
        raise SolveError(f"{pid} has no solve: block (only requirement puzzles are solved)")
    if any(M.is_placeholder(r.value) for r in p.requirement[1:]):
        raise SolveError(f"{pid}: only the first requirement is solved; the others are fixed values")
    if p.requirement[0].op not in (">=", ">"):
        raise SolveError("only >= requirements are solved in slice one")
    led = reference_ledger(campaign, pid)
    rows = [evaluate(campaign, led, p, c) for c in candidates(p)]
    rule = p.solve["rule"]
    if rule == "split":
        # a choice over the carry limit (or breaking a fixed requirement) can't win however far it sees (Chapter 4's
        # scout glass): when exactly one choice is left, the requirement is its worst step rounded down, as for "at"
        free = sorted((r for r in rows if not r.get("blocked")), key=lambda r: -r["worst"])
        if not free:
            raise SolveError(f"{pid}: every choice is over the carry limit or breaks a fixed requirement")
        if len(free) == 1:
            best = free[0]
            if not any(r["worst"] >= best["worst"] for r in rows if r.get("blocked")):
                raise SolveError(f"{pid}: the one carryable choice also reaches furthest: split by reach instead")
            value = sig_round(best["worst"], 3, "down")
        else:
            best, second = free[0], free[1]
            if not best["worst"] > second["worst"] * SPLIT_MIN_RATIO:
                raise SolveError(f"{pid}: the best two choices are within {SPLIT_MIN_RATIO - 1:.0%} "
                                 f"({best['worst']:.3g} vs {second['worst']:.3g}): no real decision")
            value = sig_round(math.sqrt(best["worst"] * second["worst"]), 3)
        ref, must_fail = best["candidate"], [r["candidate"] for r in sorted(rows, key=lambda r: -r["worst"]) if r is not best]
    elif rule == "at":
        key = p.unlocked[0].key
        d = p.solve["design"][key]
        at = next(r for r in rows if r["candidate"][key] == float(d))
        if at["blocked"]:
            raise SolveError(f"{pid}: the authored design is over the drake's carry limit or breaks a fixed requirement")
        value = sig_round(at["worst"], 3, "down")
        ok = [r for r in rows if r["worst"] >= value and not r["blocked"]]
        bad = [r for r in rows if r["worst"] < value]
        if not ok or not bad:
            raise SolveError(f"{pid}: every swept design {'passes' if not bad else 'fails'}: no real decision")
        pick = min if p.solve["objective"] == "min" else max
        ref = pick(ok, key=lambda r: r["candidate"][key])["candidate"]
        side = [r for r in bad if (r["candidate"][key] < ref[key]) == (p.solve["objective"] == "min")]
        if not side:
            raise SolveError(f"{pid}: no failing design on the far side of the reference solution")
        must_fail = [(max if p.solve["objective"] == "min" else min)(side, key=lambda r: r["candidate"][key])["candidate"]]
        # an economy chapter: the nearest design that meets the reach but is too heavy to carry (or breaks a fixed
        # requirement) fails too
        heavy = [r for r in rows if r["blocked"] and r["worst"] >= value]
        if heavy:
            must_fail.append(min(heavy, key=lambda r: abs(r["candidate"][key] - ref[key]))["candidate"])
    else:
        if rows[0]["blocked"]:
            raise SolveError(f"{pid}: the reference ledger's design is over the drake's carry limit")
        value = sig_round(rows[0]["worst"] * (1.0 - p.solve.get("slack", 0.0)), 2, "down")
        ref, must_fail = None, []
    gate = [dict(candidate=r["candidate"], **n) for r in rows
            if r["candidate"] == (ref or {}) or r["candidate"] in must_fail for n in r["notices"]]
    if gate:
        raise SolveError(f"{pid}: a reference or must-fail design trips the validity envelope: {gate[0]}")
    return dict(puzzle=pid, rule=rule, metric=p.requirement[0].metric, op=p.requirement[0].op, rows=rows,
                requirement=value, reference_solution=ref, must_fail=must_fail, model_version=__version__)


def report(sol: dict) -> str:
    lines = [f"{sol['puzzle']}: rule {sol['rule']}, {sol['metric']} {sol['op']} (worst step), model {sol['model_version']}"]
    for r in sol["rows"]:
        cand = ", ".join(f"{k}={v}" for k, v in r["candidate"].items()) or "(reference ledger design)"
        steps = "; ".join(f"{k}: {_fmt(v['value'])}" for k, v in r["steps"].items())
        mark = "pass" if r["worst"] >= sol["requirement"] and not r.get("blocked") else "fail"
        lines.append(f"  {cand:<40} worst {r['worst']:.4g}  {mark}  [{steps}]" + (f"  envelope: {len(r['notices'])}" if r["notices"] else "")
                     + (f"  weight {r['weight_kg']:.2f} kg" if r.get("weight_kg") is not None else "") + ("  OVER CARRY" if r.get("over_carry") else "") + "".join(f"  BREAKS {b}" for b in r.get("broken", ())))
    lines.append(f"  requirement: {sol['metric']} {sol['op']} {sol['requirement']:g}")
    lines.append(f"  reference solution: {sol['reference_solution']}")
    lines.append(f"  must fail: {sol['must_fail']}")
    return "\n".join(lines)


def _fmt(v) -> str:
    if isinstance(v, dict) and "value_km" in v:
        return f"{v['value_km']:.4g} km" + ("" if v["status"] == "within" else f" ({v['status']})")
    return f"{v:.4g}" if isinstance(v, float) else str(v)


# ----------------------------------------------------------------------------- freeze: write values into the YAML
def _scalar_positions(text: str) -> dict[tuple, yaml.Node]:
    """Every scalar node of a YAML document by its key path, with its exact start and end marks."""
    out = {}

    def walk(node, path):
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                walk(v, path + (k.value,))
        elif isinstance(node, yaml.SequenceNode):
            for i, v in enumerate(node.value):
                walk(v, path + (i,))
        else:
            out[path] = node
    walk(yaml.compose(text), ())
    return out


def _yaml_value(v) -> str:
    if isinstance(v, float):
        return repr(v)
    return yaml.safe_dump(v, default_flow_style=True).strip().removesuffix("...").strip()


def freeze(campaign: M.Campaign, pid: str, data_dir: str | Path | None = None, sol: dict | None = None) -> list[str]:
    """Write the solved values into the puzzle's YAML. Returns the changed key paths. Only PLACEHOLDERs and earlier
    frozen values of the same keys are replaced; nothing else in the file changes."""
    data_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    sol = sol or solve(campaign, pid)
    p = campaign.puzzles[pid]
    rel = p.source.rsplit(":", 1)[0]
    path = data_dir / rel
    text = path.read_text(encoding="utf-8")
    nodes = _scalar_positions(text)
    doc = yaml.safe_load(text)
    idx = next(i for i, x in enumerate(doc["puzzles"]) if x.get("id") == pid)
    base = ("puzzles", idx)
    edits = {base + ("requirement", 0, "value"): sol["requirement"],
             base + ("solve", "frozen_with"): sol["model_version"]}
    if sol["reference_solution"] is not None:
        for k, v in sol["reference_solution"].items():
            edits[base + ("test", "reference_solution", k)] = v
        for j, c in enumerate(sol["must_fail"]):
            for k, v in c.items():
                edits[base + ("test", "must_fail", j, k)] = v
        have = len(doc["puzzles"][idx].get("test", {}).get("must_fail", []))
        if have != len(sol["must_fail"]):
            raise SolveError(f"{pid}: the YAML lists {have} must-fail design(s), the solve found {len(sol['must_fail'])}")
    spans = []
    for kp, v in edits.items():
        node = nodes.get(kp)
        if node is None:
            raise SolveError(f"{pid}: {'.'.join(map(str, kp[2:]))} is not in {rel}")
        text_v = json.dumps(v) if kp[-1] == "frozen_with" else _yaml_value(v)    # a version never parses as a number
        spans.append((node.start_mark.index, node.end_mark.index, text_v, kp))
    for a, b, new, _kp in sorted(spans, reverse=True):
        text = text[:a] + new + text[b:]
    path.write_text(text, encoding="utf-8")
    return [".".join(map(str, kp[2:])) for *_x, kp in spans]


def main(args) -> int:
    import sys
    try:
        campaign = load_campaign(args.data)
        sol = solve(campaign, args.puzzle)
        print(report(sol))
        if args.cmd == "freeze":
            changed = freeze(campaign, args.puzzle, args.data, sol)
            print(f"froze {len(changed)} value(s) in {campaign.puzzles[args.puzzle].source.rsplit(':', 1)[0]}: {', '.join(changed)}")
            load_campaign(args.data)           # the file still loads
    except (SolveError, JudgeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0

