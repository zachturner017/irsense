"""The economy: game-layer design rules and SWaP-C prices (technical doc, module layout; game design doc, "Free lunches").

Rules of thumb invented for the game, kept out of the engine. Read from ``data/economy.yaml``:

- :func:`apply_rules` turns a design's overrides into the overrides the engine sees, closing the optics free lunches
  (wavefront-error floor, transmission from the element count, jitter from the gimbal grade, the cold stop). It
  returns what it imposed, so the verdict can show the player (judge step 3).
- :func:`price` gives the design's weight, power, size and cost (judge step 7), and :func:`carry_check` holds the
  weight against the drake's carry limit.

Only chapters marked ``economy: true`` use them, so the slice-one chapters keep the grades they were frozen with.
Nothing here imports or changes the physics engine; it reads the page's validated config for current values.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from ..guided import merge
from .loader import DATA_DIR, page_config

ECONOMY_FILE = "economy.yaml"
RULE_IDS = ("wavefront_floor", "elements", "gimbal", "cold_stop")
BUDGET_LEDGERS = ("weight_kg", "power_w", "cost_silver")
SWAPC_UNITS = dict(weight_kg="kg", power_w="W", size_l="L", cost_silver="silver")


class EconomyError(ValueError):
    pass


@dataclass(frozen=True)
class Economy:
    rules: dict
    swapc: dict
    carry_limit_kg: dict
    texts: dict                  # rule id -> the player-facing line
    budgets: dict = None         # chapter number -> {weight_kg, power_w, cost_silver}: what thrift stars count against


def _pos(x, where: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0:
        raise EconomyError(f"{where}: expected a positive number, got {x!r}")
    return float(x)


def parse(doc: dict) -> Economy:
    """Validate the economy document (raises :class:`EconomyError` naming the bad entry)."""
    if not isinstance(doc, dict) or set(doc) != {"version", "rules", "swapc", "carry_limit_kg", "budgets"}:
        raise EconomyError("economy.yaml takes version, rules, swapc, carry_limit_kg and budgets")
    rules = doc["rules"]
    if not isinstance(rules, dict) or set(rules) != set(RULE_IDS):
        raise EconomyError(f"rules must be exactly {RULE_IDS}")
    texts = {}
    for rid in RULE_IDS:
        t = rules[rid].get("text") if isinstance(rules[rid], dict) else None
        if not isinstance(t, str) or not t.strip():
            raise EconomyError(f"rules.{rid}.text: every rule says in one line what it imposes")
        texts[rid] = t.strip()
    wf = rules["wavefront_floor"]
    for k in ("waves", "aperture_ref_m", "f_number_ref"):
        _pos(wf.get(k), f"rules.wavefront_floor.{k}")
    for k in ("aperture_power", "f_number_power"):
        if not isinstance(wf.get(k), (int, float)) or wf[k] < 0:
            raise EconomyError(f"rules.wavefront_floor.{k}: expected a number >= 0")
    el = rules["elements"]
    if not 0 < _pos(el.get("per_element"), "rules.elements.per_element") <= 1:
        raise EconomyError("rules.elements.per_element must be at most 1")
    rows = el.get("by_f_number")
    if not isinstance(rows, list) or not rows or "f_number_below" in rows[-1]:
        raise EconomyError("rules.elements.by_f_number: rows by rising f_number_below, the last row without one")
    last = 0.0
    for i, r in enumerate(rows):
        if not isinstance(r.get("elements"), int) or r["elements"] < 1:
            raise EconomyError(f"rules.elements.by_f_number[{i}].elements: a whole number of elements")
        if i < len(rows) - 1:
            b = _pos(r.get("f_number_below"), f"rules.elements.by_f_number[{i}].f_number_below")
            if b <= last:
                raise EconomyError("rules.elements.by_f_number: f_number_below must rise")
            last = b
    gb = rules["gimbal"]
    if not isinstance(gb.get("grades"), dict) or gb.get("default") not in gb["grades"]:
        raise EconomyError("rules.gimbal: grades, and a default that is one of them")
    for g, v in gb["grades"].items():
        if not isinstance(v, dict) or not isinstance(v.get("jitter_urad_rms"), (int, float)) or v["jitter_urad_rms"] < 0:
            raise EconomyError(f"rules.gimbal.grades.{g}.jitter_urad_rms: expected a number >= 0")
    cs = rules["cold_stop"]
    if _pos(cs.get("f_number"), "rules.cold_stop.f_number") < 0.5:
        raise EconomyError("rules.cold_stop.f_number must be at least 0.5")
    _pos(cs.get("cooled_below_k"), "rules.cold_stop.cooled_below_k")
    sw = doc["swapc"]
    for part in ("body", "cooler"):
        for k in ("weight_kg", "power_w", "cost_silver"):
            _pos(sw.get(part, {}).get(k), f"swapc.{part}.{k}")
    for k in ("kg_per_m3", "silver_per_m2"):
        _pos(sw.get("glass", {}).get(k), f"swapc.glass.{k}")
    for k in ("barrel_kg_per_m", "size_margin_m", "size_extra_length_m"):
        _pos(sw.get(k), f"swapc.{k}")
    _pos(sw.get("fuel", {}).get("kg_per_wh"), "swapc.fuel.kg_per_wh")
    if set(sw.get("gimbals", {})) != set(gb["grades"]):
        raise EconomyError("swapc.gimbals prices every gimbal grade, and only those")
    for g, v in sw["gimbals"].items():
        for k in ("weight_kg", "power_w", "cost_silver"):
            _pos(v.get(k), f"swapc.gimbals.{g}.{k}")
    cl = doc["carry_limit_kg"]
    if not isinstance(cl, dict) or not cl:
        raise EconomyError("carry_limit_kg: at least one drake")
    for k, v in cl.items():
        _pos(v, f"carry_limit_kg.{k}")
    bd = doc["budgets"]
    if not isinstance(bd, dict):
        raise EconomyError("budgets: chapter number -> {weight_kg, power_w, cost_silver}")
    budgets = {}
    for ch, b in bd.items():
        if isinstance(ch, bool) or not isinstance(ch, int) or ch < 1:
            raise EconomyError(f"budgets.{ch}: keys are chapter numbers")
        if not isinstance(b, dict) or set(b) != set(BUDGET_LEDGERS):
            raise EconomyError(f"budgets.{ch}: exactly {BUDGET_LEDGERS}")
        budgets[ch] = {k: _pos(b[k], f"budgets.{ch}.{k}") for k in BUDGET_LEDGERS}
    return Economy(rules=rules, swapc=sw, carry_limit_kg={k: float(v) for k, v in cl.items()}, texts=texts, budgets=budgets)


@lru_cache(maxsize=4)
def load(data_dir: str | None = None) -> Economy:
    path = Path(data_dir or DATA_DIR) / ECONOMY_FILE
    return parse(yaml.safe_load(path.read_text(encoding="utf-8")))


# ----------------------------------------------------------------------------- design rules
def elements_for(eco: Economy, f_number: float) -> int:
    for r in eco.rules["elements"]["by_f_number"]:
        if "f_number_below" not in r or f_number < r["f_number_below"]:
            return int(r["elements"])
    raise AssertionError("unreachable: the last row has no f_number_below")


def wavefront_floor(eco: Economy, aperture_m: float, f_number: float) -> float:
    w = eco.rules["wavefront_floor"]
    return float(w["waves"] * (aperture_m / w["aperture_ref_m"]) ** w["aperture_power"]
                 * (w["f_number_ref"] / f_number) ** w["f_number_power"])


def cold_shield_efficiency(f_stop: float, f_number: float) -> float:
    """Share of the out-of-cone view a cold stop of F-number ``f_stop`` blocks for glass of ``f_number`` (projected
    solid angle of a cone of F-number N is pi / (4 N^2) of the hemisphere's pi)."""
    if f_number <= f_stop:
        return 1.0
    return (1 - 1 / (4 * f_stop ** 2)) / (1 - 1 / (4 * f_number ** 2))


def is_cooled(det, eco: Economy) -> bool:
    """A photon crystal colder than ``cooled_below_k`` needs a dewar and frost engine; an uncooled (thermal) one never does."""
    return det.kind == "photon" and det.temperature_k < eco.rules["cold_stop"]["cooled_below_k"]


def _optics(page: str, overrides: dict):
    cfg = page_config(page, overrides)
    return cfg.optics, cfg.detector


def apply_rules(page: str, overrides: dict, *, gimbal: str | None = None, eco: Economy | None = None) -> tuple[dict, list[dict]]:
    """The overrides the engine sees, and what the rules imposed: ``[{rule, key, value, was, text}]``, one row per
    imposed key, in the order the rules run (gimbal, cold stop, elements, wavefront floor)."""
    eco = eco or load()
    grade = gimbal or eco.rules["gimbal"]["default"]
    if grade not in eco.rules["gimbal"]["grades"]:
        raise EconomyError(f"unknown gimbal grade {grade!r}")
    opt, det = _optics(page, overrides)
    out = copy.deepcopy(overrides)
    imposed = []

    def put(rule, key, value, was):
        nonlocal out
        sect, name = key.split(".")
        out = merge(out, {sect: {name: value}})
        imposed.append(dict(rule=rule, key=key, value=value, was=was, text=eco.texts[rule]))

    put("gimbal", "optics.jitter_urad_rms", float(eco.rules["gimbal"]["grades"][grade]["jitter_urad_rms"]), opt.jitter_urad_rms)
    D, f = float(opt.aperture_diameter_m), float(opt.focal_length_m)
    cs = eco.rules["cold_stop"]
    cooled = is_cooled(det, eco)
    if cooled:
        f_stop = float(cs["f_number"])
        if f / D < f_stop:
            put("cold_stop", "optics.aperture_diameter_m", f / f_stop, D)
            D = f / f_stop
    F = f / D
    n = elements_for(eco, F)
    put("elements", "optics.transmission", round(float(eco.rules["elements"]["per_element"]) ** n, 6), opt.transmission)
    floor = wavefront_floor(eco, D, F)
    if opt.wfe_rms_waves_at_band_center < floor:
        put("wavefront_floor", "optics.wfe_rms_waves_at_band_center", round(floor, 6), opt.wfe_rms_waves_at_band_center)
    if cooled:
        put("cold_stop", "optics.cold_shield_efficiency", round(cold_shield_efficiency(float(cs["f_number"]), F), 6),
            opt.cold_shield_efficiency)
    return out, imposed


# ----------------------------------------------------------------------------- SWaP-C
def price(page: str, overrides: dict, *, gimbal: str | None = None, eco: Economy | None = None, patrol_h: float = 0.0) -> dict:
    """Weight, power, size and cost of the design as the player specified it (the glass they paid for, before the
    cold stop clips it), with the parts that make up each, so the UI can show where the weight goes.

    ``patrol_h``: hours of patrol the boiler must last (set by a change request, Chapter 4 on). The boiler's fuel for the
    design's whole power draw over the patrol is weighed as a part, so power costs weight (Zach, 2026-12-21)."""
    eco = eco or load()
    grade = gimbal or eco.rules["gimbal"]["default"]
    sw = eco.swapc
    opt, det = _optics(page, overrides)
    D, f = float(opt.aperture_diameter_m), float(opt.focal_length_m)
    cooled = is_cooled(det, eco)
    F_work = max(f / D, eco.rules["cold_stop"]["f_number"]) if cooled else f / D
    n = elements_for(eco, F_work)
    parts = {
        "body": dict(sw["body"]),
        "glass": dict(weight_kg=sw["glass"]["kg_per_m3"] * n * D ** 3, power_w=0.0,
                      cost_silver=sw["glass"]["silver_per_m2"] * n * math.pi / 4 * D ** 2),
        "barrel": dict(weight_kg=sw["barrel_kg_per_m"] * f, power_w=0.0, cost_silver=0.0),
        "gimbal": dict(sw["gimbals"][grade]),
    }
    if cooled:
        parts["cooler"] = dict(sw["cooler"])
    if patrol_h < 0:
        raise EconomyError("patrol_h must be at least 0")
    if patrol_h > 0:
        watts = sum(p["power_w"] for p in parts.values())
        parts["fuel"] = dict(weight_kg=sw["fuel"]["kg_per_wh"] * watts * patrol_h, power_w=0.0, cost_silver=0.0)
    tot = {k: sum(p[k] for p in parts.values()) for k in ("weight_kg", "power_w", "cost_silver")}
    size_l = math.pi / 4 * (D + sw["size_margin_m"]) ** 2 * (f + sw["size_extra_length_m"]) * 1000.0
    r = lambda x: round(float(x), 3)       # noqa: E731
    return dict(weight_kg=r(tot["weight_kg"]), power_w=r(tot["power_w"]), size_l=r(size_l), cost_silver=r(tot["cost_silver"]),
                elements=n, gimbal=grade, patrol_h=r(patrol_h),
                parts={k: {m: r(v) for m, v in p.items()} for k, p in parts.items()}, units=dict(SWAPC_UNITS))


def carry_check(weight_kg: float, drake: str, eco: Economy | None = None) -> dict:
    eco = eco or load()
    if drake not in eco.carry_limit_kg:
        raise EconomyError(f"no carry limit for {drake!r} in economy.yaml")
    limit = eco.carry_limit_kg[drake]
    return dict(drake=drake, limit_kg=limit, weight_kg=round(float(weight_kg), 3), passed=bool(weight_kg <= limit),
                ratio=limit / weight_kg if weight_kg > 0 else math.inf)


# ----------------------------------------------------------------------------- thrift
def thrift(swapc: dict, chapter: int, eco: Economy | None = None) -> dict:
    """What the design spends against the chapter's budget: each ledger's share, and the largest (the one that binds).
    The game doc's thrift axis ("SWaP-C spent / budget"); the four ledgers are combined by their tightest (Zach,
    2026-12-21: thrift stars from Chapter 4, backfilled to Chapter 3). Size has no budget."""
    eco = eco or load()
    if chapter not in eco.budgets:
        raise EconomyError(f"economy.yaml has no budget for chapter {chapter}")
    b = eco.budgets[chapter]
    shares = {k: float(swapc[k]) / b[k] for k in BUDGET_LEDGERS}
    binding = max(shares, key=shares.get)
    return dict(spend=round(shares[binding], 4), binding=binding, shares={k: round(v, 4) for k, v in shares.items()},
                budget=dict(b))


def thrift_stars(cutoffs, spend: float) -> int:
    """Stars for a spend: three at or under the last (smallest) cut-off, two under the second, one under the first."""
    return sum(1 for c in cutoffs if spend <= c + 1e-12)
