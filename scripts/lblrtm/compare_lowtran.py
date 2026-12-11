"""Run the 198 held-out LOWTRAN7 paths through LBLRTM and write the per-path comparison.

Usage: python scripts/lblrtm/compare_lowtran.py OUT.npz     (needs the env vars of lblio.py)
The difference LBLRTM - LOWTRAN7 is what the existing band model inherited from its reference.
"""
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import lblio  # noqa: E402

d = np.load(Path(__file__).parents[2] / "src/irsense/data/lowtran_validation.npz")
nu = d["nu"].astype(float)
n = len(d["model"])
T_lbl = np.full(d["T_ref"].shape, np.nan)
secs = np.zeros(n)
for i in range(n):
    t = time.perf_counter()
    T_lbl[i], _ = lblio.run_bins(int(d["model"][i]), int(d["itype"][i]), float(d["h1"][i]),
                                 float(d["dep"][i]), float(d["rng"][i]), nu, workers=4)
    secs[i] = time.perf_counter() - t
    print(i, n, round(secs[i], 1), flush=True)
np.savez_compressed(sys.argv[1], T_lbl=T_lbl, T_lt7=d["T_ref"], nu=nu, secs=secs,
                    **{k: d[k] for k in ("model", "itype", "h1", "dep", "rng")})
