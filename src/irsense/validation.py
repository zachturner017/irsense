"""Compare band models with held-out reference spectra (LBLRTM and, as a regression, LOWTRAN7).

No reference code is needed to run any of this; the reference spectra ship as data files."""
from __future__ import annotations

from pathlib import Path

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
    # The LOWTRAN7 file is a regression of the Phase 0 fit against the data it was fitted to, so it uses
    # that fit explicitly and not whichever model is currently shipped.
    p0 = np.load(DATA_DIR / atm.LOWTRAN7_BAND_MODEL_FILE)
    bm = atm.MolecularBandModel({k: p0[k] for k in p0.files})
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


# ----------------------------------------------------------------------------------------------
# Phase 4: validation against held-out LBLRTM line-by-line reference paths.
#
# The reference file (data/lblrtm_validation.npz) is written by scripts/pack_validation.py from the
# LBLRTM runs of scripts/build_lblrtm_data.py; it holds, per case, the geometry, the atmosphere
# override and the 20 cm^-1 band-mean transmittance. Nothing here needs LBLRTM.
# ----------------------------------------------------------------------------------------------
BANDS = {"SWIR 0.9-1.7 um": (0.9, 1.7), "SWIR 1.0-2.5 um": (1.0, 2.5), "MWIR 3-5 um": (3.0, 5.0),
         "MWIR window 3.7-4.2 um": (3.7, 4.2), "LWIR 8-12 um": (8.0, 12.0), "LWIR 8-14 um": (8.0, 14.0)}
#: Phase 4 acceptance targets on band-mean transmittance rms (docs/PLAN.md); a band that misses its
#: target must be excluded from the validity envelope and reported as such.
TARGETS = {"SWIR 0.9-1.7 um": 0.02, "SWIR 1.0-2.5 um": 0.02, "MWIR 3-5 um": 0.02,
           "MWIR window 3.7-4.2 um": 0.02, "LWIR 8-12 um": 0.03, "LWIR 8-14 um": 0.03}
LBLRTM_FILE = DATA_DIR / "lblrtm_validation.npz"


def case_geometry(kind: str, h1: float, h2: float, dep: float, rng: float) -> atm.PathGeometry:
    """Engine path for a reference case (kinds: horizontal, down, up, air)."""
    if kind == "horizontal":
        return atm.make_path(h1, 0.0, rng, constant_altitude=True)
    if kind == "down":
        return atm.make_path(h1, dep, atm.range_to_height(h1, dep, 0.0))
    if kind == "up":
        return atm.make_path(h1, -dep, atm.range_to_height(h1, -dep, 50.0), max_ds_km=1.0)
    if kind == "air":
        return atm.make_path(h1, float(atm.depression_for_range(h1, h2, rng)), rng)
    raise ValueError(kind)


def case_profile(model_name: str, dT0: float | None, rh0: float | None) -> atm.Profile:
    """Reference atmosphere, or the engine's surface temperature-offset / relative-humidity override."""
    base = atm.Profile.from_afgl(model_name)
    if dT0 is None and rh0 is None:
        return base
    return atm.Profile.from_afgl(model_name, T0_k=None if dT0 is None else float(base.T_k[0]) + dT0, rh0=rh0)


def load_lblrtm_reference(path=None) -> dict | None:
    f = path or LBLRTM_FILE
    if not Path(f).exists():
        return None
    d = np.load(f, allow_pickle=False)
    return {k: d[k] for k in d.files}


def _select_bins(model_nu, ref_nu):
    idx = np.searchsorted(model_nu, ref_nu)
    idx = np.clip(idx, 0, len(model_nu) - 1)
    if not np.allclose(model_nu[idx], ref_nu, atol=1e-3):
        raise ValueError("reference bins are not a subset of the model's grid")
    return idx


def evaluate_lblrtm(ref: dict | None = None, model: atm.MolecularBandModel | None = None) -> dict:
    """Band-mean transmittance error of the band model against the LBLRTM reference.

    Returns overall statistics per band (rms, worst |error|, bias, target and whether it is met) and the
    same rms broken down by path kind, by atmosphere and by reference split.
    """
    ref = ref if ref is not None else load_lblrtm_reference()
    if ref is None:
        raise FileNotFoundError("no LBLRTM reference file; see docs/VALIDATION.md")
    model = model or atm.MolecularBandModel()
    names = [str(x) for x in ref["model_names"]]
    nu = np.asarray(ref["nu"], float)
    cols = _select_bins(np.asarray(model.nu, float), nu)
    lam = 1e4 / nu
    profs = {}
    pred = np.full(ref["T_ref"].shape, np.nan)
    for i in range(len(ref["model"])):
        m = int(ref["model"][i])
        dT0 = None if np.isnan(ref["dT0"][i]) else float(ref["dT0"][i])
        rh0 = None if np.isnan(ref["rh0"][i]) else float(ref["rh0"][i])
        key = (m, dT0, rh0)
        prof = profs.setdefault(key, case_profile(names[m], dT0, rh0))
        g = case_geometry(str(ref["kind"][i]), float(ref["h1"][i]), float(ref["h2"][i]),
                          float(ref["dep"][i]), float(ref["rng"][i]))
        pred[i] = model.transmittance(atm.path_amounts(prof, g))[-1][cols]
    err_bin = pred - ref["T_ref"].astype(float)
    kinds = np.asarray(ref["kind"]).astype(str)
    splits = np.asarray(ref["split"]).astype(str)
    models = np.asarray(ref["model"]).astype(int)

    def rms(x):
        return float(np.sqrt(np.mean(x ** 2)))

    out = {"n_cases": int(len(pred)), "rms_per_bin": rms(err_bin), "bands": {}}
    for band, (lo, hi) in BANDS.items():
        msk = (lam >= lo) & (lam <= hi)
        if not msk.any():
            continue
        e = pred[:, msk].mean(1) - ref["T_ref"][:, msk].astype(float).mean(1)
        out["bands"][band] = dict(
            rms=rms(e), max_abs=float(np.max(np.abs(e))), bias=float(e.mean()), target=TARGETS[band],
            meets_target=bool(rms(e) <= TARGETS[band]),
            by_kind={k: rms(e[kinds == k]) for k in sorted(set(kinds))},
            by_atmosphere={names[m]: rms(e[models == m]) for m in sorted(set(models))},
            by_split={s: dict(n=int((splits == s).sum()), rms=rms(e[splits == s]),
                              max_abs=float(np.max(np.abs(e[splits == s]))))
                      for s in sorted(set(splits))})
    return out
