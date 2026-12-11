"""Pack held-out LBLRTM shards into src/irsense/data/lblrtm_validation.npz.

    python scripts/pack_validation.py --data out/lblrtm [--splits val val_perturbed val_long] [--out FILE]

Stores per case the geometry, the atmosphere override and the 20 cm^-1 band-mean transmittance (float32).
The reference spectra are derived from AER's LBLRTM and line file; see THIRD_PARTY.md for the notice that
accompanies them. Training shards are never packed.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "lblrtm"))
import cases as C  # noqa: E402
from build_lblrtm_data import case_id  # noqa: E402

NOTICE = (
    "Copyright (c) Atmospheric and Environmental Research, Inc., 2020. All rights reserved. Atmospheric and "
    "Environmental Research, Inc. (AER) grants USER the right to download, install, use and copy this database "
    "for scientific and research purposes only. This database may be redistributed as long as this copyright "
    "notice is reproduced on any copy made and appropriate acknowledgment is given to AER. This database or any "
    "modified version of this database may not be incorporated into any proprietary product or commercial "
    "product offered for sale without express written consent of AER. This database is provided as is without "
    "any express or implied warranties. Reference transmittances computed with LBLRTM (Clough et al., 2005, "
    "JQSRT 91, 233), AER line file v3.9 and MT_CKD, developed at AER.")

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="out/lblrtm")
ap.add_argument("--splits", nargs="+", default=["val", "val_perturbed", "val_long"])
ap.add_argument("--out", default=str(Path(__file__).parents[1] / "src/irsense/data/lblrtm_validation.npz"))
a = ap.parse_args()
if "train" in a.splits:
    raise SystemExit("refusing to pack the training split as validation data")
rows = []
for s in a.splits:
    by_id = {case_id(c): c for c in C.make_cases(s)}
    for f in sorted((Path(a.data) / s).glob("*.npz")):
        if f.stem in by_id:
            d = np.load(f)
            rows.append((by_id[f.stem], d["T_tot"], d["nu"]))
nan = lambda v: np.nan if v is None else v
np.savez_compressed(
    a.out, nu=rows[0][2], T_ref=np.array([r[1] for r in rows], "f4"),
    model=np.array([r[0]["model"] for r in rows]), kind=np.array([r[0]["kind"] for r in rows]),
    h1=np.array([r[0]["h1"] for r in rows]), h2=np.array([r[0]["h2"] for r in rows]),
    dep=np.array([r[0]["dep"] for r in rows]), rng=np.array([r[0]["rng"] for r in rows]),
    dT0=np.array([nan(r[0]["dT0"]) for r in rows]), rh0=np.array([nan(r[0]["rh0"]) for r in rows]),
    split=np.array([r[0]["split"] for r in rows]), model_names=np.array(C.MODEL_NAMES),
    notice=np.array(NOTICE))
print(f"packed {len(rows)} cases -> {a.out}")
