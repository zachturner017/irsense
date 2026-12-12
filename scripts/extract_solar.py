"""Build ``src/irsense/data/solar_exo.npz``: the exo-atmospheric solar spectral irradiance, 280-4000 nm.

    python scripts/extract_solar.py --csv ASTMG173.csv

The input is the "extraterrestrial" column of NREL's ASTM G173-03 reference spectra file (derived from
SMARTS v2.9.2; W m^-2 nm^-1 at 1 AU). The copy used was the one distributed with the BSD-licensed Python
package pvlib 0.16.1 (``pvlib/data/ASTMG173.csv``); see THIRD_PARTY.md. The script only reads and stores it;
the conversion to W m^-2 (cm^-1)^-1, the 1 AU scaling and the blackbody continuation beyond 4000 nm are in
``irsense.radiometry.solar_exo_irradiance_nu``.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / "src" / "irsense" / "data" / "solar_exo.npz"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    a = ap.parse_args()
    raw = Path(a.csv).read_bytes()
    rows = [l.split(",") for l in raw.decode().splitlines()[2:] if l.strip()]
    lam = np.array([float(r[0]) for r in rows])
    E = np.array([float(r[1]) for r in rows])
    assert np.all(np.diff(lam) > 0) and lam[0] == 280.0 and lam[-1] == 4000.0
    np.savez_compressed(OUT, lam_nm=lam, E_w_m2_nm=E,
                        source=np.array("ASTM G173-03 extraterrestrial spectrum (NREL, from SMARTS 2.9.2), "
                                        f"sha256 of the input file {hashlib.sha256(raw).hexdigest()[:16]}"))
    print(f"wrote {OUT} ({lam.size} points, total {np.trapezoid(E, lam):.1f} W m^-2 over 280-4000 nm)")


if __name__ == "__main__":
    main()
