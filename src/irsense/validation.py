"""Compare the shipped band model with held-out LOWTRAN7 reference spectra (no LOWTRAN needed)."""
from __future__ import annotations

import numpy as np

from . import atmosphere as atm
from .atmosphere import DATA_DIR


def _geometry(itype, h1, dep, rng):
    if itype == 1:
        return atm.make_path(h1, 0.0, rng, constant_altitude=True)
    if itype == 2:
        return atm.make_path(h1, dep, atm.range_to_height(h1, dep, 0.0))
    return atm.make_path(h1, -dep, atm.range_to_height(h1, -dep, 50.0), max_ds_km=1.0)


def run_validation() -> dict:
    d = np.load(DATA_DIR / "lowtran_validation.npz")
    names = [str(x) for x in d["model_names"]]
    bm = atm.MolecularBandModel()
    nu = d["nu"]; lam = 1e4 / nu
    bands = {"MWIR 3-5 um": (lam >= 3) & (lam <= 5), "MWIR window 3.7-4.2 um": (lam >= 3.7) & (lam <= 4.2),
             "LWIR 8-12 um": (lam >= 8) & (lam <= 12)}
    profs = {}
    rows = []
    T_mod = []
    for i in range(len(d["model"])):
        m = int(d["model"][i])
        prof = profs.setdefault(m, atm.Profile.from_afgl(names[m]))
        try:
            g = _geometry(int(d["itype"][i]), float(d["h1"][i]), float(d["dep"][i]), float(d["rng"][i]))
        except ValueError:
            T_mod.append(np.full(nu.size, np.nan)); continue
        T_mod.append(bm.transmittance(atm.path_amounts(prof, g))[-1])
    T_mod = np.array(T_mod)
    ok = np.isfinite(T_mod[:, 0])
    T_ref = d["T_ref"].astype(float)
    err = (T_mod - T_ref)[ok]
    out = {"n_cases": int(ok.sum()), "rms_per_bin": float(np.sqrt(np.mean(err ** 2))), "bands": {}}
    for k, msk in bands.items():
        e = (T_mod[ok][:, msk].mean(1) - T_ref[ok][:, msk].mean(1))
        out["bands"][k] = dict(rms=float(np.sqrt(np.mean(e ** 2))), max_abs=float(np.max(np.abs(e))), bias=float(e.mean()))
    out["_arrays"] = dict(nu=nu, T_mod=T_mod, T_ref=T_ref, ok=ok, itype=d["itype"], bands=bands)
    return out
