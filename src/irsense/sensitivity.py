"""Sensitivity of the headline to each control: range at Pd 0.9 as one control sweeps its typical range.

Every other input stays at the current configuration, with the range sweep widened to 2–250 km (log, 48 points, 24 at preview) so the crossing is found. Points are spaced evenly (log-spaced for controls
flagged ``log``), evaluated at preview fidelity (every second range, relaxed thermal spin-up), so the
curves show direction and relative size, not exact values; the current value is always one of the
points' neighbours but the displayed headline comes from the full evaluation.
"""
from __future__ import annotations

import numpy as np

from . import engine
from .config import Config, control_schema

N_POINTS = 7
MAX_KEYS = 80


def sweepable() -> dict[str, dict]:
    """Controls that have a numeric typical range: ``{key: schema control}``."""
    return {c["key"]: c for c in control_schema()["controls"]
            if c["type"] in ("float", "int") and c.get("typical") and c.get("control", True)}


def values_for(ctl: dict, n: int = N_POINTS) -> list:
    lo, hi = ctl["typical"]
    v = np.geomspace(lo, hi, n) if ctl.get("log") else np.linspace(lo, hi, n)
    if ctl["type"] == "int":
        v = np.unique(np.round(v).astype(int))
        return [int(x) for x in v]
    return [float(x) for x in v]


def sweep_key(cfg: Config, key: str, ctl: dict, cancel=None) -> dict:
    """One control's curve: points that fail validation (e.g. an inverted band) are skipped."""
    base = cfg.to_dict()
    # a long sweep so the Pd 0.9 crossing is found even for strong imagers (the user's own sweep may end first)
    base["platform"]["ranges"] = dict(start_km=2.0, stop_km=250.0, num=48, log=True)
    pts = []
    for v in values_for(ctl):
        engine._check(cancel)
        d = _set(base, key, v)
        try:
            c = Config.from_dict(d)
        except (ValueError, TypeError):
            continue
        try:
            h = engine.headline(engine.evaluate(c, fidelity="preview", cancel=cancel))["range_pd90"]
        except engine.Cancelled:
            raise
        except ValueError:
            continue
        pts.append(dict(value=v, km=h["value_km"], status=h["status"]))
    return dict(key=key, points=pts)


def _set(base: dict, key: str, v) -> dict:
    import copy
    d = copy.deepcopy(base)
    cur = d
    *parents, last = key.split(".")
    for p in parents:
        cur = cur[p]
    cur[last] = v
    return d
