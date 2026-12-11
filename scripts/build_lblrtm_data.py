"""Generate LBLRTM reference band transmittances for the Phase 4 case sets (resumable).

    python scripts/build_lblrtm_data.py SPLIT [--out out/lblrtm] [--workers 4]

SPLIT is train, val, val_perturbed or val_long (see scripts/lblrtm/cases.py). For each case it runs
LBLRTM twice over 700-11100 cm^-1 (0.9-14 um) and stores, on 520 bins of 20 cm^-1:
  T_tot  all seven molecules + MT_CKD continuum
  T_mix  CO2, N2O, CO, CH4, O2 lines only (no continuum): the "uniformly mixed" part the fit separates
One .npz per case under OUT/SPLIT/, so an interrupted run resumes. Needs the env vars of lblio.py plus
LNFL_TAPE3_MIX. The output is not committed (docs/PLAN.md: redistribution of reference tables is
undecided); only fitted coefficients and summary numbers go in the repository.
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent / "lblrtm"))
import cases as C  # noqa: E402
import lblio  # noqa: E402

CENTERS = np.arange(710.0, 11100.0, 20.0)     # 520 bins, 0.9-14 um


def case_id(c) -> str:
    return hashlib.sha1(json.dumps(C.key(c), sort_keys=True, default=str).encode()).hexdigest()[:12]


def run_case(c, workers):
    kw = C.lblrtm_args(c)
    prof = C.lblrtm_profile(c)
    t0 = time.perf_counter()
    T_tot, cpu1 = lblio.run_bins(**kw, centers=CENTERS, workers=workers, profile=prof)
    T_mix, cpu2 = lblio.run_bins(**kw, centers=CENTERS, workers=workers, profile=prof,
                                 tape3=os.environ["LNFL_TAPE3_MIX"], continuum=0)
    return T_tot, T_mix, cpu1 + cpu2, time.perf_counter() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("split")
    ap.add_argument("--out", default="out/lblrtm")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="first N cases only (smoke test)")
    a = ap.parse_args()
    out = Path(a.out) / a.split
    out.mkdir(parents=True, exist_ok=True)
    cs = C.make_cases(a.split)[: a.limit or None]
    for i, c in enumerate(cs):
        f = out / f"{case_id(c)}.npz"
        if f.exists() or f.with_suffix(".skip").exists():
            continue
        try:
            T_tot, T_mix, cpu, wall = run_case(c, a.workers)
        except RuntimeError as e:       # LBLRTM refused the geometry: record it, do not stop the run
            f.with_suffix(".skip").write_text(f"{json.dumps(c, default=str)}\n{str(e)[-300:]}\n")
            print(f"{a.split} {i + 1}/{len(cs)} SKIPPED {c['kind']} {C.key(c)}", flush=True)
            continue
        np.savez_compressed(f, T_tot=T_tot.astype("f4"), T_mix=T_mix.astype("f4"), nu=CENTERS,
                            case=json.dumps(c, default=str), cpu_s=cpu, wall_s=wall)
        print(f"{a.split} {i + 1}/{len(cs)} {c['kind']} cpu {cpu:.0f}s wall {wall:.0f}s", flush=True)


if __name__ == "__main__":
    main()
