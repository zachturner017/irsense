"""Phase 4 case design: training and held-out paths for the LBLRTM refit and validation.

Every case is a dict with
  model   0..5 index into the six AFGL atmospheres
  kind    'horizontal' | 'down' (slant to the ground) | 'up' (slant to space) | 'air' (air-to-air)
  h1, h2  end altitudes in km (h2 = 0 for 'down', unused for 'horizontal' and 'up')
  dep     depression (down) or elevation (up) in degrees; 0 otherwise
  rng     path length in km ('horizontal' and 'air'); 0 otherwise
  dT0, rh0   surface temperature offset (K) and surface relative humidity of the engine's own
             Profile.from_afgl override (None, None = reference atmosphere)
  split   'train' | 'val' | 'val_perturbed' | 'val_long'

Sets are disjoint by construction (different value grids; random sets use fixed seeds and are checked
against the grids) and `check_disjoint` verifies it. Scope per docs/PLAN.md Phase 4: sensor altitude
0-15 km, path length up to 200 km, six atmospheres. `profile_for(case)` returns the engine's Profile so
the fit sees exactly the atmosphere LBLRTM was given.
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
from irsense import atmosphere as atm  # noqa: E402

MODEL_NAMES = list(atm.MODEL_IDS)
MAX_PATH_KM = 200.0
SEED_PERTURBED = 20261211
SEED_LONG = 20261212

TRAIN = dict(
    H=[0, 1, 2, 3, 5, 7, 10, 12, 15], R=[0.3, 1, 3, 10, 30, 100, 200],
    DOWN_H=[1, 2, 3, 5, 8, 12, 15], DOWN_D=[2, 5, 10, 20, 40, 70],
    AIR_H1=[0, 4, 8, 12], AIR_H2=[2, 6, 10, 15], AIR_R=[10, 40, 100, 200],
    UP_H=[0, 6, 14], UP_D=[5, 30, 80])
VAL = dict(
    H=[0.5, 4, 9, 13.5], R=[0.6, 2, 7, 25, 70, 150],
    DOWN_H=[1.5, 4, 9, 14], DOWN_D=[3, 7, 15, 30, 55],
    AIR_H1=[1, 5, 10, 14], AIR_H2=[3, 8, 12.5], AIR_R=[15, 50, 130, 190],
    UP_H=[2, 10], UP_D=[10, 20, 50])


def _case(model, kind, h1, h2=0.0, dep=0.0, rng=0.0, dT0=None, rh0=None, split="train"):
    return dict(model=model, kind=kind, h1=float(h1), h2=float(h2), dep=float(dep), rng=float(rng),
                dT0=dT0, rh0=rh0, split=split)


def feasible(c) -> bool:
    """Geometry exists in the engine and respects the 200 km cap."""
    try:
        if c["kind"] == "horizontal":
            return c["rng"] <= MAX_PATH_KM
        if c["kind"] == "down":
            return atm.range_to_height(c["h1"], c["dep"], 0.0) <= MAX_PATH_KM
        if c["kind"] == "up":
            atm.range_to_height(c["h1"], -c["dep"], 50.0)
            return True
        if c["kind"] == "air":
            if c["h1"] == c["h2"] or c["rng"] < abs(c["h1"] - c["h2"]) * 1.0001:
                return False
            atm.depression_for_range(c["h1"], c["h2"], c["rng"])
            return True
    except (ValueError, FloatingPointError):
        return False
    return False


def _grid(G, split):
    out = []
    for m in range(6):
        out += [_case(m, "horizontal", h, rng=r, split=split) for h, r in itertools.product(G["H"], G["R"])]
        out += [_case(m, "down", h, dep=d, split=split) for h, d in itertools.product(G["DOWN_H"], G["DOWN_D"])]
        out += [_case(m, "air", h1, h2, rng=r, split=split)
                for h1, h2, r in itertools.product(G["AIR_H1"], G["AIR_H2"], G["AIR_R"])]
        out += [_case(m, "up", h, dep=d, split=split) for h, d in itertools.product(G["UP_H"], G["UP_D"])]
    return out


def _random_geometry(rng, model, split, lo_alt=0.0, hi_alt=15.0, kinds=("horizontal", "down", "air"),
                     r_lo=3.0, r_hi=200.0, dT0=None, rh0=None, avoid=()):
    """Draw one feasible case; values are drawn continuous so they cannot hit the training grids."""
    while True:
        kind = kinds[rng.integers(len(kinds))]
        h1 = rng.uniform(lo_alt, hi_alt)
        if kind == "horizontal":
            c = _case(model, kind, h1, rng=np.exp(rng.uniform(np.log(r_lo), np.log(r_hi))))
        elif kind == "down":
            c = _case(model, kind, h1, dep=np.exp(rng.uniform(np.log(2.0), np.log(70.0))))
        else:
            c = _case(model, kind, h1, rng.uniform(lo_alt, hi_alt),
                      rng=np.exp(rng.uniform(np.log(r_lo), np.log(r_hi))))
        c.update(dT0=dT0, rh0=rh0, split=split)
        for k in ("h1", "h2", "dep", "rng"):
            c[k] = round(c[k], 3)
        if feasible(c):
            return c


def make_cases(split: str) -> list[dict]:
    if split == "train":
        cs = _grid(TRAIN, "train")
    elif split == "val":
        cs = _grid(VAL, "val")
    elif split == "val_perturbed":
        # same family the engine can produce: surface T offset and surface RH, tapered over 3 km
        r = np.random.default_rng(SEED_PERTURBED)
        cs = [_random_geometry(r, m, split, dT0=round(float(r.uniform(-12, 12)), 2),
                               rh0=round(float(r.uniform(0.1, 1.0)), 3))
              for m in range(6) for _ in range(12)]
    elif split == "val_long":
        # long air-to-air paths with both ends at 10-15 km (where the old fit was never tested)
        r = np.random.default_rng(SEED_LONG)
        cs = [_random_geometry(r, m, split, lo_alt=10.0, hi_alt=15.0, kinds=("air",), r_lo=100.0)
              for m in range(6) for _ in range(8)]
    else:
        raise ValueError(split)
    return [c for c in cs if feasible(c)]


def profile_for(c) -> atm.Profile:
    prof = atm.Profile.from_afgl(MODEL_NAMES[c["model"]])
    if c["dT0"] is None and c["rh0"] is None:
        return prof
    ref = prof
    return atm.Profile.from_afgl(MODEL_NAMES[c["model"]],
                                 T0_k=None if c["dT0"] is None else float(ref.T_k[0]) + c["dT0"],
                                 rh0=c["rh0"])


def geometry_for(c) -> atm.PathGeometry:
    """The engine's path for this case (what the fit's absorber amounts are computed from)."""
    k = c["kind"]
    if k == "horizontal":
        return atm.make_path(c["h1"], 0.0, c["rng"], constant_altitude=True)
    if k == "down":
        return atm.make_path(c["h1"], c["dep"], atm.range_to_height(c["h1"], c["dep"], 0.0))
    if k == "up":
        return atm.make_path(c["h1"], -c["dep"], atm.range_to_height(c["h1"], -c["dep"], 50.0), max_ds_km=1.0)
    dep = float(atm.depression_for_range(c["h1"], c["h2"], c["rng"]))
    return atm.make_path(c["h1"], dep, c["rng"])


def lblrtm_args(c) -> dict:
    """Keyword arguments for lblio.run_bins (profile is added by `lblrtm_profile`)."""
    k = c["kind"]
    if k == "horizontal":
        return dict(model=c["model"], itype=1, h1=c["h1"], dep=0.0, rng=c["rng"])
    if k == "down":
        return dict(model=c["model"], itype=2, h1=c["h1"], dep=c["dep"], rng=0.0)
    if k == "up":
        return dict(model=c["model"], itype=3, h1=c["h1"], dep=c["dep"], rng=0.0)
    return dict(model=c["model"], itype=2, h1=c["h1"], dep=0.0, rng=c["rng"], h2=c["h2"])


def lblrtm_profile(c) -> dict | None:
    """User profile for perturbed cases (None for reference atmospheres, which use LBLRTM's built-in)."""
    if c["dT0"] is None and c["rh0"] is None:
        return None
    p = profile_for(c)
    d = np.load(atm.DATA_DIR / "afgl_profiles.npz")
    z = np.unique(np.concatenate([d["alt_km"], np.arange(0.0, 6.0, 0.5)]))
    pr, T, rw, o3 = p.at(z)
    ppmv = rw * atm.R_UNIV * T / (atm.MW_H2O * pr * 100.0) * 1e6       # g m^-3 -> ppmv
    return dict(z_km=z, p_hpa=pr, t_k=T, h2o_ppmv=ppmv, o3_ppmv=o3)


def key(c):
    return (c["model"], c["kind"], c["h1"], c["h2"], c["dep"], c["rng"], c["dT0"], c["rh0"])


def check_disjoint(sets: dict[str, list[dict]]) -> None:
    seen: dict = {}
    for name, cs in sets.items():
        for c in cs:
            k = key(c)
            if k in seen and seen[k] != name:
                raise AssertionError(f"case {k} is in both {seen[k]} and {name}")
            seen[k] = name


def all_sets() -> dict[str, list[dict]]:
    s = {n: make_cases(n) for n in ("train", "val", "val_perturbed", "val_long")}
    check_disjoint(s)
    return s


if __name__ == "__main__":
    for n, cs in all_sets().items():
        from collections import Counter
        print(n, len(cs), dict(Counter(c["kind"] for c in cs)))
