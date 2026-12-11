"""Fit the molecular band model to LBLRTM reference transmittances (Phase 4, step 3).

    python scripts/fit_band_model.py --data out/lblrtm --out OUT.npz [--eval-splits val val_long ...]

Reads the per-case shards written by scripts/build_lblrtm_data.py, computes the engine's own absorber
amounts for each case (same geometry and profile the reference was run with), and fits per bin the same
Goody / continuum form as `build_lowtran_data.py`. `evaluate` reports band-mean errors per band and
per path class; it is also what the step 4 validation uses.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

sys.path.insert(0, str(Path(__file__).parent / "lblrtm"))
import cases as C  # noqa: E402
from irsense import atmosphere as atm  # noqa: E402

G = atm.goody
KEYS = ["A", "Apf", "W", "Wpf", "X", "C2", "O"]
BANDS = {"SWIR 0.9-1.7": (0.9, 1.7), "SWIR 1.0-2.5": (1.0, 2.5), "MWIR 3-5": (3.0, 5.0),
         "MWIR 3.7-4.2": (3.7, 4.2), "LWIR 8-12": (8.0, 12.0), "LWIR 8-14": (8.0, 14.0)}


def load_split(data_dir, split, limit=None):
    """Rows of dict(case, amt (final amounts), T_tot, T_mix, nu) for every shard of ``split``."""
    rows = []
    by_id = {}
    sys.path.insert(0, str(Path(__file__).parent))
    from build_lblrtm_data import case_id
    for c in C.make_cases(split):
        by_id[case_id(c)] = c
    for f in sorted((Path(data_dir) / split).glob("*.npz")):
        c = by_id.get(f.stem)
        if c is None:
            continue
        d = np.load(f)
        a = atm.path_amounts(C.profile_for(c), C.geometry_for(c))
        rows.append(dict(case=c, amt={k: float(getattr(a, k)[-1]) for k in KEYS},
                         T_tot=d["T_tot"].astype(float), T_mix=d["T_mix"].astype(float), nu=d["nu"]))
        if limit and len(rows) >= limit:
            break
    return rows


def _final(rows):
    am = {k: np.array([r["amt"][k] for r in rows]) for k in KEYS}
    pfa = np.where(am["A"] > 0, am["Apf"] / np.maximum(am["A"], 1e-30), 1.0)
    pfw = np.where(am["W"] > 0, am["Wpf"] / np.maximum(am["W"], 1e-30), 1.0)
    return am, pfa, pfw


def fit_bins(rows):
    am, pfa, pfw = _final(rows)
    nu = rows[0]["nu"]
    Ttot = np.array([r["T_tot"] for r in rows])
    Tmix = np.array([r["T_mix"] for r in rows])
    A, W = am["A"], am["W"]
    nb = len(nu)
    P = {k: np.zeros(nb) for k in ("ka", "ga", "kw", "gw", "cw", "cn", "co")}
    for j in range(nb):
        ym = np.clip(Tmix[:, j], 0.0, 1.0)
        best = (1e9, None)
        for lk in np.linspace(-12, 9, 22):
            for lg in np.linspace(-9, 5, 15):
                r = np.sum((np.exp(-G(np.exp(lk) * A, np.exp(lg) * pfa)) - ym) ** 2)
                if r < best[0]:
                    best = (r, (lk, lg))
        f = lambda th: np.exp(-G(np.exp(th[0]) * A, np.exp(th[1]) * pfa)) - ym
        sol = least_squares(f, best[1], bounds=([-20, -12], [12, 8]), x_scale=1.0)
        P["ka"][j], P["ga"][j] = np.exp(sol.x[0]), np.exp(sol.x[1])
        ok = Tmix[:, j] > 0.03
        if ok.sum() < 10:           # mixed gases opaque for almost every path: rest is unobservable
            P["kw"][j], P["gw"][j] = 1e-9, 1.0
            continue
        yr = np.clip(Ttot[ok, j] / np.maximum(Tmix[ok, j], 0.03), 0, 1)
        Wk, pw, Xk, C2k, Ok = W[ok], pfw[ok], am["X"][ok], am["C2"][ok], am["O"][ok]

        def model_rest(th):
            tau = G(np.exp(th[0]) * Wk, np.exp(th[1]) * pw) + th[2] * Xk + th[3] * C2k + th[4] * Ok
            return np.exp(-tau)
        g = lambda th: model_rest(th) - yr
        best = (1e9, None)
        for lk in np.linspace(-8, 6, 15):
            for lg in np.linspace(-8, 4, 13):
                th = np.array([lk, lg, 0.1, 0.0, 0.0])
                r = np.sum(g(th) ** 2)
                if r < best[0]:
                    best = (r, th)
        sol = least_squares(g, best[1], bounds=([-20, -12, 0, 0, 0], [10, 6, 50, 5, 2000]),
                            x_scale=[1, 1, 0.1, 0.01, 1.0])
        P["kw"][j], P["gw"][j] = np.exp(sol.x[0]), np.exp(sol.x[1])
        P["cw"][j], P["cn"][j], P["co"][j] = sol.x[2:]
    P["nu"] = nu
    return P


class _A:   # minimal PathAmounts stand-in carrying only final amounts
    def __init__(self, amt):
        for k in KEYS:
            setattr(self, k, np.array([0.0, amt[k]]))


def predict(P, rows):
    mdl = atm.MolecularBandModel(P)
    return np.array([mdl.transmittance(_A(r["amt"]))[-1] for r in rows])


def band_masks(nu):
    lam = 1e4 / nu
    return {k: (lam >= lo) & (lam <= hi) for k, (lo, hi) in BANDS.items()}


def evaluate(P, rows):
    """rms, worst |error| and bias of band-mean T per band (overall and per path class)."""
    if not rows:
        return {}
    nu = np.asarray(P["nu"], float)
    pred = predict(P, rows)
    ref = np.array([r["T_tot"] for r in rows])
    kinds = np.array([r["case"]["kind"] for r in rows])
    out = {"n": len(rows), "rms_bin": float(np.sqrt(np.mean((pred - ref) ** 2)))}
    for name, m in band_masks(nu).items():
        e = pred[:, m].mean(1) - ref[:, m].mean(1)
        out[name] = dict(rms=float(np.sqrt(np.mean(e ** 2))), worst=float(np.max(np.abs(e))), bias=float(e.mean()),
                         by_kind={k: float(np.sqrt(np.mean(e[kinds == k] ** 2))) for k in sorted(set(kinds))})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="out/lblrtm")
    ap.add_argument("--out", required=True)
    ap.add_argument("--eval-splits", nargs="*", default=[])
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    train = load_split(a.data, "train", a.limit)
    print(len(train), "training paths")
    P = fit_bins(train)
    np.savez_compressed(a.out, **P)
    print("train:", json.dumps(evaluate(P, train), indent=1)[:1500])
    for s in a.eval_splits:
        print(s, json.dumps(evaluate(P, load_split(a.data, s)), indent=1)[:2500])


if __name__ == "__main__":
    main()
