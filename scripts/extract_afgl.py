"""Extract the six AFGL reference atmospheres from the LOWTRAN7 Fortran source.

LOWTRAN7 is a U.S. Government (AFGL/AFRL) work. This script reads the BLOCK DATA
MLATMB DATA statements and writes ``src/irsense/data/afgl_profiles.npz``.

Usage:  python scripts/extract_afgl.py            (requires `pip install lowtran`)
"""
from __future__ import annotations
import re
from pathlib import Path
import numpy as np

try:
    import lowtran
except ImportError as e:  # pragma: no cover
    raise SystemExit("pip install lowtran  (only needed to regenerate the data files)") from e

SRC = Path(lowtran.__file__).parent / "fortran" / "lowtran7.f"
OUT = Path(__file__).resolve().parents[1] / "src" / "irsense" / "data" / "afgl_profiles.npz"
MODEL_NAMES = ["tropical", "midlatitude_summer", "midlatitude_winter",
               "subarctic_summer", "subarctic_winter", "us_standard_1976"]


def parse_data_blocks(text: str) -> dict[str, np.ndarray]:
    """Parse ``DATA NAME/ v1, v2, ... /`` statements (continuation char in column 6)."""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if "BLOCK DATA MLATMB" in l.upper())
    end = next(i for i, l in enumerate(lines) if l.upper().replace(" ", "").startswith("ENDBLOCKDATAMLATMB"))
    blocks: dict[str, list[str]] = {}
    name, buf = None, []
    for l in lines[start:end]:
        if l[:1] in ("C", "c", "*"):          # comment line (column 1)
            continue
        m = re.match(r"^\s{6}DATA\s+(\w+)\s*/(.*)$", l)
        if m:
            name, buf = m.group(1).upper(), [m.group(2)]
        elif name is not None and len(l) > 6 and l[5] not in (" ", "0"):   # continuation
            buf.append(l[6:])
        elif name is not None and l.strip():
            name = None
            continue
        if name is not None and buf and buf[-1].rstrip().endswith("/"):
            blocks[name] = buf
            name = None
    out = {}
    for k, v in blocks.items():
        joined = " ".join(v).replace("/", " ")
        out[k] = np.array([float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", joined)])
    return out


def main():
    d = parse_data_blocks(SRC.read_text(errors="ignore"))
    alt = d["ALT"]
    n = len(alt)
    assert n == 50, n
    P = np.stack([d[f"P{i}"] for i in range(1, 7)])
    T = np.stack([d[f"T{i}"] for i in range(1, 7)])
    H2O = np.stack([d[f"AMOL{i}1"] for i in range(1, 7)])   # ppmv
    O3 = np.stack([d[f"AMOL{i}3"] for i in range(1, 7)])    # ppmv
    for a in (P, T, H2O, O3):
        assert a.shape == (6, 50), a.shape
    np.savez_compressed(OUT, alt_km=alt, p_hpa=P, t_k=T, h2o_ppmv=H2O, o3_ppmv=O3,
                        names=np.array(MODEL_NAMES))
    print("wrote", OUT)
    print("surface T:", T[:, 0], "\nsurface P:", P[:, 0], "\nsurface H2O ppmv:", H2O[:, 0])

if __name__ == "__main__":
    main()
