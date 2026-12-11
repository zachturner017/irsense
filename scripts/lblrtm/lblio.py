"""LBLRTM reference harness: write TAPE5, run LNFL/LBLRTM, read optical depth, average to bins.

Offline tool for building the Phase 4 reference data. Needs a local build of AER's LBLRTM and LNFL and
the AER line file (see docs/PLAN.md, "Phase 4 plan"). None of those are vendored. Paths come from the
environment: LBLRTM_EXE, LNFL_EXE, LBLRTM_NC (absco-ref_wv-mt-ckd.nc), LNFL_TAPE3 (binary line file).

Conventions
-----------
* Geometry follows the LOWTRAN7 cases in ``scripts/build_lowtran_data.py``: ``itype`` 1 horizontal at
  ``h1`` for ``rng`` km; 2 slant from ``h1`` down to the ground at depression ``dep`` deg; 3 slant from
  ``h1`` up to space at elevation ``dep`` deg.  Zenith angle at H1 = 90 + dep (down) or 90 - dep (up).
* Molecules 1-7 (H2O CO2 O3 N2O CO CH4 O2) from the AER line file; MT_CKD continuum on; no aerosol.
* TAPE12 holds optical depth on a fine grid (double precision); transmittance is exp(-tau).
* A "bin" is the boxcar mean of monochromatic transmittance over [nu-10, nu+10) cm^-1.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import numpy as np

LNFL_FIRST_MOL = 7           # molecules 1..7
MODEL_NAMES = ["tropical", "midlatitude_summer", "midlatitude_winter", "subarctic_summer",
               "subarctic_winter", "us_standard_1976"]   # LBLRTM MODEL 1..6 (same order as LOWTRAN7)


def _env(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        raise RuntimeError(f"set {name} (see scripts/lblrtm/lblio.py)")
    return v


def _profile_records(profile: dict, model: int) -> list[str]:
    """Records 3.4-3.6 for a user profile: pressure (mb), temperature (K), H2O and O3 (ppmv) per level.

    The other five molecules take LBLRTM's default profile of ``model`` (JCHAR digit 1..6).
    ``profile`` keys: z_km, p_hpa, t_k, h2o_ppmv, o3_ppmv (ascending altitude, first level at the ground).
    """
    z = np.asarray(profile["z_km"], float)
    n = len(z)
    L = [f"{n:5d} user profile"]
    default = str(model + 1)
    jchar = ("A", default, "A", default, default, default, default)   # H2O, O3 in ppmv; rest default
    for k in range(n):
        L.append(f"{z[k]:10.3f}{profile['p_hpa'][k]:10.4f}{profile['t_k'][k]:10.3f}"
                 f"     AA   {''.join(jchar):<40s}")
        vals = [profile["h2o_ppmv"][k], 0.0, profile["o3_ppmv"][k], 0.0, 0.0, 0.0, 0.0]
        L.append("".join(f"{v:10.3E}" for v in vals))
    return L


def tape5(model: int, itype: int, h1: float, dep: float, rng: float, v1: float, v2: float,
          title: str = "irsense reference", profile: dict | None = None, h2: float = 0.0,
          nmol: int = LNFL_FIRST_MOL, continuum: int = 1) -> str:
    """TAPE5 text. ``model`` is 0..5 (index into MODEL_NAMES).

    ``itype`` 2 with ``rng`` > 0 and ``dep`` = 0 is a path between ``h1`` and ``h2`` of slant length
    ``rng`` km (LBLRTM derives the angle); with ``rng`` = 0 the angle comes from ``dep`` as before.
    ``profile`` replaces the built-in atmosphere (MODEL 0) with a user profile, see _profile_records.
    """
    L = [f"$ {title}",
         f" HI=1 F4=1 CN={continuum} AE=0 EM=0 SC=0 FI=0 PL=0 TS=0 AM=1 MG=0 LA=0 OD=0 XS=0   00   00",
         f"{v1:10.3f}{v2:10.3f}",
         f"{0 if profile else model + 1:5d}{itype:5d}{0:5d}{1:5d}{0:5d}{nmol:5d}{0:5d}"]
    if itype == 1:
        L.append(f"{h1:10.3f}{'':20}{rng:10.3f}")
    elif itype == 2:
        if rng > 0:
            L.append(f"{h1:10.3f}{h2:10.3f}{0.0:10.3f}{rng:10.3f}")
        else:
            L.append(f"{h1:10.3f}{h2:10.3f}{90.0 + dep:10.3f}")
        L.append(f"{0.0:10.3f}")
    elif itype == 3:
        L.append(f"{h1:10.3f}{0.0:10.3f}{90.0 - dep:10.3f}")   # H2 ignored for path to space
        L.append(f"{0.0:10.3f}")
    else:
        raise ValueError(itype)
    if profile is not None:
        L += _profile_records(profile, model)
    L += ["-1.", "%" * 55]
    return "\n".join(L) + "\n"


def read_tape12(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Read optical depth panels written by LBLRTM (gfortran, 4-byte record markers, 8-byte reals)."""
    b = Path(path).read_bytes()
    pos = struct.unpack_from("<i", b, 0)[0] + 8          # skip file header record
    V, O = [], []
    while pos < len(b):
        n = struct.unpack_from("<i", b, pos)[0]
        v1, v2 = struct.unpack_from("<dd", b, pos + 4)
        pos += 8 + n
        n2 = struct.unpack_from("<i", b, pos)[0]
        d = np.frombuffer(b, "<f8", n2 // 8, pos + 4)
        pos += 8 + n2
        # panels share an end point, so drop the duplicate
        V.append(np.linspace(v1, v2, len(d)))
        O.append(d)
    return np.concatenate(V), np.concatenate(O)


def run(model: int, itype: int, h1: float, dep: float, rng: float, v1: float, v2: float,
        workdir: str | Path | None = None, keep: bool = False, profile: dict | None = None,
        h2: float = 0.0, tape3: str | None = None, continuum: int = 1) -> tuple[np.ndarray, np.ndarray, float]:
    """Run LBLRTM once. Returns (nu, tau, seconds)."""
    import time
    wd = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="lbl_"))
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "TAPE5").write_text(tape5(model, itype, h1, dep, rng, v1, v2, profile=profile, h2=h2, continuum=continuum))
    for name, src in (("TAPE3", tape3 or _env("LNFL_TAPE3")), ("absco-ref_wv-mt-ckd.nc", _env("LBLRTM_NC"))):
        link = wd / name
        if not link.exists():
            link.symlink_to(src)
    t0 = time.perf_counter()
    r = subprocess.run([_env("LBLRTM_EXE")], cwd=wd, capture_output=True, text=True)
    dt = time.perf_counter() - t0
    if not (wd / "TAPE12").exists() or (wd / "TAPE12").stat().st_size == 0:
        raise RuntimeError(f"LBLRTM failed in {wd}:\n{r.stdout[-800:]}\n{r.stderr[-800:]}")
    nu, tau = read_tape12(wd / "TAPE12")
    if not keep:
        shutil.rmtree(wd, ignore_errors=True)
    return nu, tau, dt


def bin_mean_T(nu: np.ndarray, tau: np.ndarray, centers: np.ndarray, width: float = 20.0) -> np.ndarray:
    """Boxcar mean of exp(-tau) over [c - w/2, c + w/2) for each centre (NaN where no samples)."""
    T = np.exp(-tau)
    edges = np.concatenate([centers - width / 2, [centers[-1] + width / 2]])
    idx = np.searchsorted(nu, edges)
    cs = np.concatenate([[0.0], np.cumsum(T)])
    cnt = np.diff(idx)
    out = np.full(len(centers), np.nan)
    ok = cnt > 0
    out[ok] = (cs[idx[1:]] - cs[idx[:-1]])[ok] / cnt[ok]
    return out


MAX_WINDOW = 2000.0   # LBLRTM stops when V2 - V1 > 2020 cm^-1


def run_bins(model: int, itype: int, h1: float, dep: float, rng: float, centers: np.ndarray,
             width: float = 20.0, window: float = 1000.0, workers: int = 1, profile: dict | None = None,
             h2: float = 0.0, tape3: str | None = None, continuum: int = 1) -> tuple[np.ndarray, float]:
    """Band-mean transmittance on ``centers`` (cm^-1, uniform ``width`` spacing).

    The spectrum is split into windows of ``window`` cm^-1 (<= MAX_WINDOW) aligned to bin edges, one
    LBLRTM run each; ``workers`` > 1 runs windows concurrently. Returns (T per bin, summed run seconds).
    """
    from concurrent.futures import ThreadPoolExecutor
    if window > MAX_WINDOW:
        raise ValueError("window too large for LBLRTM")
    per = int(round(window / width))
    chunks = [centers[i:i + per] for i in range(0, len(centers), per)]

    def one(c):
        lo, hi = c[0] - width / 2, c[-1] + width / 2
        nu, tau, dt = run(model, itype, h1, dep, rng, lo, hi, profile=profile, h2=h2,
                             tape3=tape3, continuum=continuum)
        return bin_mean_T(nu, tau, c, width), dt

    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(one, chunks))
    return np.concatenate([r[0] for r in res]), sum(r[1] for r in res)
