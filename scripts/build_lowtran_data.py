"""Fit the molecular band model to LOWTRAN7 and write the shipped data files.

Needs ``pip install lowtran cmake ninja meson`` plus a Fortran compiler (gfortran).
End users never need to run this: the generated ``.npz`` files are committed.

Outputs (in src/irsense/data):
  molecular_band_model.npz   per-bin Goody / continuum parameters (216 bins, 20 cm^-1)
  lowtran_validation.npz     held-out LOWTRAN7 reference spectra used by `irsense validate`
"""
from __future__ import annotations
import sys, time
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from irsense import atmosphere as atm            # noqa: E402

from lowtran.base import check, nm2lt7           # noqa: E402

LT = check()
LO_NM, HI_NM, STEP = 2000.0, 14000.0, 20.0
MODEL_NAMES = list(atm.MODEL_IDS)                # index 0..5 -> LOWTRAN model 1..6


def lt_run(model_idx, itype, h1, h2, angle, rng):
    wls, wll, nwl = nm2lt7(LO_NM, HI_NM, STEP)
    Tx, V, Alam, trace, unif, *_ = LT.lwtrn7(True, nwl, wll, wls, STEP, model_idx + 1, itype, 0, 0, 0, 0,
                                             [0.0], [0.0], [0.0], [0.0] * 12, h1, h2, angle, rng)
    return V.copy(), Tx[:, 9].copy(), (unif * trace).copy()


def geometry_for(case):
    itype, h1, dep, rng = case["itype"], case["h1"], case["dep"], case["rng"]
    if itype == 1:
        return atm.make_path(h1, 0.0, rng, constant_altitude=True)
    if itype == 2:
        return atm.make_path(h1, dep, atm.range_to_height(h1, dep, 0.0))
    return atm.make_path(h1, -dep, atm.range_to_height(h1, -dep, 50.0), max_ds_km=1.0)   # to 50 km


def lt_for(case, m):
    itype, h1, dep, rng = case["itype"], case["h1"], case["dep"], case["rng"]
    if itype == 1:
        return lt_run(m, 1, h1, 0.0, 90.0, rng)
    if itype == 2:
        return lt_run(m, 2, h1, 0.0, 90.0 + dep, 0.0)
    return lt_run(m, 3, h1, 0.0, 90.0 - dep, 0.0)


def make_cases(split):
    cases = []
    if split == "train":
        H = [0, 1, 2, 3, 5, 7, 10, 12]; R = [0.1, 0.3, 1, 3, 10, 30]
        D2 = [2, 5, 10, 20, 40, 70]; H2 = [0.5, 1, 2, 3, 5, 8, 12]
        D3 = [5, 15, 30, 53, 75, 90]; H3 = [0, 1, 3, 6]
    else:                       # held-out geometry (never used in the fit)
        H = [0.5, 4, 9]; R = [0.6, 2, 7, 20]
        D2 = [3, 7, 15, 30, 55]; H2 = [1.5, 4, 9]
        D3 = [10, 40, 60]; H3 = [0.5, 2]
    for h in H:
        for r in R:
            cases.append(dict(itype=1, h1=h, dep=0.0, rng=r))
    for h in H2:
        for d in D2:
            cases.append(dict(itype=2, h1=h, dep=d, rng=0.0))
    for h in H3:
        for d in D3:
            cases.append(dict(itype=3, h1=h, dep=d, rng=0.0))
    return cases


def collect(split, models):
    cases = make_cases(split)
    rows = []
    for m in models:
        prof = atm.Profile.from_afgl(MODEL_NAMES[m])
        for c in cases:
            try:
                g = geometry_for(c)
            except ValueError:          # ray passes above the (effective) horizon: no ground intercept
                continue
            a = atm.path_amounts(prof, g)
            V, Tt, Tm = lt_for(c, m)
            rows.append(dict(model=m, case=c, amt=a, T_tot=Tt, T_mix=Tm, nu=V))
    return rows


def final_amounts(rows):
    keys = ["A", "Apf", "W", "Wpf", "X", "C2", "O"]
    return {k: np.array([r["amt"].__dict__[k][-1] for r in rows]) for k in keys}


def fit_bins(rows):
    am = final_amounts(rows)
    nu = rows[0]["nu"]
    Ttot = np.array([r["T_tot"] for r in rows])          # (N, nbin)
    Tmix = np.array([r["T_mix"] for r in rows])
    A, Apf = am["A"], am["Apf"]
    pfa = np.where(A > 0, Apf / np.maximum(A, 1e-30), 1.0)
    W, Wpf = am["W"], am["Wpf"]
    pfw = np.where(W > 0, Wpf / np.maximum(W, 1e-30), 1.0)
    nb = len(nu)
    P = {k: np.zeros(nb) for k in ("ka", "ga", "kw", "gw", "cw", "cn", "co")}
    G = atm.goody
    for j in range(nb):
        ym = np.clip(Tmix[:, j], 0.0, 1.0)
        # ---- mixed gases: coarse grid then refine
        best = (1e9, None)
        for lk in np.linspace(-12, 9, 22):
            for lg in np.linspace(-9, 5, 15):
                r = np.sum((np.exp(-G(np.exp(lk) * A, np.exp(lg) * pfa)) - ym) ** 2)
                if r < best[0]:
                    best = (r, (lk, lg))
        f = lambda th: np.exp(-G(np.exp(th[0]) * A, np.exp(th[1]) * pfa)) - ym
        sol = least_squares(f, best[1], bounds=([-20, -12], [12, 8]), x_scale=1.0)
        P["ka"][j], P["ga"][j] = np.exp(sol.x[0]), np.exp(sol.x[1])
        # ---- rest (H2O lines + continuum + N2 CIA + O3)
        ok = Tmix[:, j] > 0.03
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


def evaluate(P, rows):
    mdl = atm.MolecularBandModel(P)
    err_bin, band = [], {"MWIR 3-5": [], "LWIR 8-12": [], "MWIR 3.7-4.2": []}
    nu = P["nu"]; lam = 1e4 / nu
    sel = {"MWIR 3-5": (lam >= 3) & (lam <= 5), "LWIR 8-12": (lam >= 8) & (lam <= 12),
           "MWIR 3.7-4.2": (lam >= 3.7) & (lam <= 4.2)}
    for r in rows:
        T = mdl.transmittance(r["amt"])[-1]
        err_bin.append(T - r["T_tot"])
        for k, m in sel.items():
            band[k].append(T[m].mean() - r["T_tot"][m].mean())
    err_bin = np.array(err_bin)
    out = {"rms_bin": float(np.sqrt(np.mean(err_bin ** 2)))}
    for k, v in band.items():
        v = np.array(v)
        out[k] = (float(np.sqrt(np.mean(v ** 2))), float(np.max(np.abs(v))), float(np.mean(v)))
    return out


def main():
    models = range(6)
    t0 = time.time()
    train = collect("train", models)
    print(f"{len(train)} training paths collected in {time.time()-t0:.1f}s")
    P = fit_bins(train)
    print(f"fit done in {time.time()-t0:.1f}s")
    print("train:", evaluate(P, train))
    val = collect("val", models)
    print(f"{len(val)} held-out paths")
    print("held-out:", evaluate(P, val))
    out = ROOT / "src" / "irsense" / "data"
    np.savez_compressed(out / "molecular_band_model.npz", **P)
    # store validation references so `irsense validate` works without LOWTRAN installed
    np.savez_compressed(
        out / "lowtran_validation.npz", nu=val[0]["nu"],
        T_ref=np.array([r["T_tot"] for r in val], dtype=np.float32),
        model=np.array([r["model"] for r in val]),
        itype=np.array([r["case"]["itype"] for r in val]),
        h1=np.array([r["case"]["h1"] for r in val]), dep=np.array([r["case"]["dep"] for r in val]),
        rng=np.array([r["case"]["rng"] for r in val]),
        model_names=np.array(MODEL_NAMES))
    print("wrote band model + validation set")


if __name__ == "__main__":
    main()
