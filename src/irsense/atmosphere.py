"""Atmospheric state, path geometry, and the LBLRTM-fitted molecular band model.

Molecular absorption
--------------------
The molecular transmittance is a *path-integrated statistical band model*
(Goody random band + Curtis-Godson scaling for inhomogeneous paths) whose
per-bin parameters were fitted to LBLRTM line-by-line transmittances (AER line
file v3.9, MT_CKD 4.3; band-mean on a 20 cm^-1 grid, 0.9-14 um) over horizontal,
slant, up-looking and air-to-air paths in the six AFGL atmospheres and perturbed
surface states (``scripts/lblrtm/cases.py``, ``scripts/fit_band_model.py``;
held-out numbers in docs/VALIDATION.md).  The Phase 0 fit to LOWTRAN7 is kept as
``molecular_band_model_lowtran7.npz`` (``scripts/build_lowtran_data.py``).  Because the
parameters multiply *physical absorber amounts* integrated along the actual
path, surface temperature / humidity / pressure overrides and arbitrary slant
geometries are handled without re-running a radiative-transfer code.

Everything here is in "height above local ground" coordinates.
"""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import numpy as np

DATA_DIR = Path(__file__).parent / "data"

T_STP = 273.15
P_STP = 1013.25
R_EARTH_KM = 6371.0
K_REFRACT = 4.0 / 3.0        # effective-Earth-radius factor (standard refraction)
G0 = 9.80665
R_DRY = 287.053
MW_H2O = 18.015
R_UNIV = 8.314462

MODEL_IDS = {
    "tropical": 0, "midlatitude_summer": 1, "midlatitude_winter": 2,
    "subarctic_summer": 3, "subarctic_winter": 4, "us_standard_1976": 5,
}


def sat_vapor_density(T_k):
    """Saturation water-vapour density [g m^-3] (same fit LOWTRAN7 uses)."""
    a = T_STP / np.asarray(T_k, dtype=float)
    return np.exp(18.9766 - 14.9595 * a - 2.43882 * a * a) * a


def sat_vapor_pressure_hpa(T_k):
    """Saturation vapour pressure over water [hPa] (Magnus form, T in K)."""
    tc = np.asarray(T_k, dtype=float) - 273.15
    return 6.1094 * np.exp(17.625 * tc / (tc + 243.04))


def std_pressure_hpa(h_m: float) -> float:
    """ISA pressure at altitude ``h_m`` (troposphere formula)."""
    return 1013.25 * (1.0 - 2.25577e-5 * h_m) ** 5.25588


@lru_cache(maxsize=1)
def _afgl():
    d = np.load(DATA_DIR / "afgl_profiles.npz")
    return {k: d[k] for k in d.files}


# --------------------------------------------------------------------------- profile
@dataclass
class Profile:
    """Thermodynamic profile on a fine height grid (height above local ground)."""
    z_km: np.ndarray
    p_hpa: np.ndarray
    T_k: np.ndarray
    rho_w: np.ndarray        # water-vapour density [g m^-3]
    o3_ppmv: np.ndarray
    model: str = ""

    def at(self, z_km):
        z = np.clip(np.asarray(z_km, dtype=float), self.z_km[0], self.z_km[-1])
        p = np.exp(np.interp(z, self.z_km, np.log(self.p_hpa)))
        T = np.interp(z, self.z_km, self.T_k)
        rw = np.interp(z, self.z_km, self.rho_w)
        o3 = np.interp(z, self.z_km, self.o3_ppmv)
        return p, T, rw, o3

    @property
    def surface(self) -> dict:
        return dict(T_k=float(self.T_k[0]), p_hpa=float(self.p_hpa[0]),
                    rh=float(self.rho_w[0] / sat_vapor_density(self.T_k[0])),
                    rho_w=float(self.rho_w[0]))

    @classmethod
    def from_afgl(cls, model: str = "midlatitude_summer", *, T0_k: float | None = None,
                  rh0: float | None = None, p0_hpa: float | None = None,
                  bl_height_km: float = 3.0) -> "Profile":
        """Reference atmosphere with optional surface-condition overrides.

        Overrides are blended into the reference profile with a linear taper that
        vanishes at ``bl_height_km`` (T offset; humidity scale factor), and
        pressure is re-integrated hydrostatically from ``p0_hpa``.
        """
        if model not in MODEL_IDS:
            raise ValueError(f"unknown atmosphere model {model!r}; choose from {sorted(MODEL_IDS)}")
        d = _afgl()
        m = MODEL_IDS[model]
        zr = d["alt_km"]
        zf = np.concatenate([np.arange(0, 12, 0.05), np.arange(12, 50.001, 0.25)])
        Tr = np.interp(zf, zr, d["t_k"][m])
        pr = np.exp(np.interp(zf, zr, np.log(d["p_hpa"][m])))
        h2o_ppmv = np.exp(np.interp(zf, zr, np.log(d["h2o_ppmv"][m])))
        o3 = np.exp(np.interp(zf, zr, np.log(np.maximum(d["o3_ppmv"][m], 1e-9))))
        rho_w_ref = h2o_ppmv * 1e-6 * (pr * 100.0) * MW_H2O / (R_UNIV * Tr)     # g m^-3
        taper = np.clip(1.0 - zf / bl_height_km, 0.0, 1.0)

        T = Tr.copy()
        if T0_k is not None:
            T = Tr + (T0_k - Tr[0]) * taper
        rho_w = rho_w_ref.copy()
        if rh0 is not None:
            T0 = T[0]
            s = rh0 * float(sat_vapor_density(T0)) / rho_w_ref[0]
            rho_w = rho_w_ref * (1.0 + (s - 1.0) * taper)
        p0 = float(p0_hpa) if p0_hpa is not None else float(pr[0])
        if T0_k is None and p0_hpa is None:
            p = pr
        else:   # hydrostatic re-integration with the modified temperature profile
            Tv = T * (1.0 + 0.61 * 1e-3 * 0.622 * rho_w / 1.2)    # small virtual-T correction
            lnp = np.empty_like(zf); lnp[0] = np.log(p0)
            dz = np.diff(zf) * 1000.0
            Tm = 0.5 * (Tv[1:] + Tv[:-1])
            lnp[1:] = lnp[0] - np.cumsum(G0 * dz / (R_DRY * Tm))
            p = np.exp(lnp)
        rho_w = np.minimum(rho_w, sat_vapor_density(T))               # no supersaturation
        return cls(zf, p, T, rho_w, o3, model)


# --------------------------------------------------------------------------- geometry
@dataclass
class PathGeometry:
    """Straight chord through an effective-radius Earth (standard refraction)."""
    s_km: np.ndarray        # node distances from the sensor
    z_km: np.ndarray        # node heights above ground
    depression_deg: float   # + looking down, - looking up

    @property
    def ds(self) -> np.ndarray:
        return np.diff(self.s_km)

    @property
    def z_mid(self) -> np.ndarray:
        return 0.5 * (self.z_km[1:] + self.z_km[:-1])


def _r_eff() -> float:
    return R_EARTH_KM * K_REFRACT


def height_along_path(h_s_km: float, depression_deg: float, s_km):
    r1 = _r_eff() + h_s_km
    sinp = np.sin(np.radians(depression_deg))
    s = np.asarray(s_km, dtype=float)
    r = np.sqrt(np.maximum(r1 * r1 + s * s - 2.0 * r1 * s * sinp, 0.0))
    return r - _r_eff()


def depression_for_range(h_s_km: float, h_t_km: float, range_km):
    """Depression angle [deg] that connects sensor height to target height at slant range."""
    r1 = _r_eff() + h_s_km
    rt = _r_eff() + h_t_km
    R = np.asarray(range_km, dtype=float)
    sinp = (r1 * r1 + R * R - rt * rt) / (2.0 * r1 * R)
    return np.degrees(np.arcsin(np.clip(sinp, -1.0, 1.0)))


def range_to_height(h_s_km: float, depression_deg: float, h_t_km: float) -> float:
    """Slant range from sensor to the height ``h_t_km`` along the given line of sight."""
    r1 = _r_eff() + h_s_km
    rt = _r_eff() + h_t_km
    sinp = np.sin(np.radians(depression_deg))
    disc = r1 * r1 * sinp * sinp - r1 * r1 + rt * rt
    if disc < 0:
        raise ValueError("line of sight never reaches the requested height")
    root = np.sqrt(disc)
    s = r1 * sinp - root if h_t_km <= h_s_km else r1 * sinp + root
    if s <= 0:
        raise ValueError("requested height is behind the sensor along this line of sight")
    return float(s)


def make_path(h_s_km: float, depression_deg: float, length_km: float, max_dz_km: float = 0.04,
              max_ds_km: float = 0.5, constant_altitude: bool = False) -> PathGeometry:
    """Discretise a line of sight into layers.

    ``constant_altitude=True`` gives an iso-height (Earth-following) path, which is
    what LOWTRAN calls a horizontal path.
    """
    if constant_altitude:
        n = int(np.clip(np.ceil(length_km / max_ds_km), 48, 2500))
        s = np.linspace(0.0, length_km, n + 1)
        return PathGeometry(s, np.full_like(s, h_s_km), 0.0)
    n0 = length_km / max_ds_km
    z_end = float(height_along_path(h_s_km, depression_deg, length_km))
    n1 = abs(z_end - h_s_km) / max_dz_km
    n = int(np.clip(np.ceil(max(n0, n1, 48)), 48, 2500))
    s = np.linspace(0.0, length_km, n + 1)
    return PathGeometry(s, np.maximum(height_along_path(h_s_km, depression_deg, s), 0.0), float(depression_deg))


# --------------------------------------------------------------------------- amounts
@dataclass
class PathAmounts:
    """Cumulative (from the sensor) absorber amounts at every path node (index 0 == 0)."""
    s_km: np.ndarray
    A: np.ndarray       # sea-level-equivalent air path [km STP]
    Apf: np.ndarray     # sum(rho_rel * pf * ds)  (for Curtis-Godson pressure factor)
    W: np.ndarray       # precipitable water [cm]
    Wpf: np.ndarray
    X: np.ndarray       # self-continuum amount
    C2: np.ndarray      # sum(rho_rel^2 ds)  (collision-induced, N2)
    O: np.ndarray       # ozone [ppmv km STP]
    T_mid: np.ndarray   # layer temperatures (for emission)
    z_mid: np.ndarray


def path_amounts(profile: Profile, geom: PathGeometry) -> PathAmounts:
    p, T, rw, o3 = profile.at(geom.z_mid)
    ds = geom.ds
    rho_rel = (p / P_STP) * (T_STP / T)
    pf = (p / P_STP) * np.sqrt(T_STP / T)
    e_atm = rw * 4.6152e-3 * T / P_STP
    cont = rw * e_atm * np.exp(1800.0 * (1.0 / T - 1.0 / 296.0))

    def cs(x):
        return np.concatenate([[0.0], np.cumsum(x)])

    return PathAmounts(
        s_km=geom.s_km, A=cs(rho_rel * ds), Apf=cs(rho_rel * pf * ds),
        W=cs(0.1 * rw * ds), Wpf=cs(0.1 * rw * pf * ds),
        X=cs(cont * ds), C2=cs(rho_rel ** 2 * ds), O=cs(o3 * rho_rel * ds),
        T_mid=T, z_mid=geom.z_mid,
    )


# --------------------------------------------------------------------------- band model
def goody(x, gamma):
    """Goody random-band optical depth for weak-line amount ``x`` and overlap ``gamma``."""
    return x / np.sqrt(1.0 + x / np.maximum(gamma, 1e-12))


BAND_MODEL_FILE = "molecular_band_model.npz"
#: The Phase 0 fit to LOWTRAN7, kept so the Phase 0 golden results can still be reproduced (tests only).
LOWTRAN7_BAND_MODEL_FILE = "molecular_band_model_lowtran7.npz"


@lru_cache(maxsize=1)
def _band_params():
    d = np.load(DATA_DIR / BAND_MODEL_FILE)
    return {k: d[k] for k in d.files}


@contextmanager
def use_band_model(filename: str):
    """Temporarily use another band-model file from ``data/`` (for tests and comparisons).

    Drops every cache that holds results computed with the previous model, on entry and on exit.
    Not thread-safe: it swaps a process-wide model.
    """
    global BAND_MODEL_FILE
    from . import cache, propagation

    def reset():
        _band_params.cache_clear()
        propagation._BAND = None
        cache.clear_all()

    prev = BAND_MODEL_FILE
    BAND_MODEL_FILE = filename
    reset()
    try:
        yield
    finally:
        BAND_MODEL_FILE = prev
        reset()


def band_model_range() -> tuple[float, float]:
    """Wavenumber range [cm^-1] covered by the shipped band model (bin centres)."""
    nu = _band_params()["nu"]
    return float(nu.min()), float(nu.max())


class MolecularBandModel:
    """LBLRTM-fitted molecular transmittance on a 20 cm^-1 band grid."""

    def __init__(self, params: dict | None = None):
        p = params or _band_params()
        self.nu = p["nu"]
        self.p = p

    def tau_mixed(self, a: PathAmounts) -> np.ndarray:
        """Optical depth of uniformly-mixed gases at every node: shape (n_nodes, n_nu)."""
        A = a.A[:, None]
        pf = np.where(a.A > 0, a.Apf / np.maximum(a.A, 1e-30), 1.0)[:, None]
        return goody(self.p["ka"][None, :] * A, self.p["ga"][None, :] * pf)

    def tau_rest(self, a: PathAmounts) -> np.ndarray:
        """Optical depth of water vapour (lines+continuum), N2 CIA and ozone."""
        W = a.W[:, None]
        pfw = np.where(a.W > 0, a.Wpf / np.maximum(a.W, 1e-30), 1.0)[:, None]
        t = goody(self.p["kw"][None, :] * W, self.p["gw"][None, :] * pfw)
        t = t + self.p["cw"][None, :] * a.X[:, None] + self.p["cn"][None, :] * a.C2[:, None] \
            + self.p["co"][None, :] * a.O[:, None]
        return t

    def tau(self, a: PathAmounts) -> np.ndarray:
        return self.tau_mixed(a) + self.tau_rest(a)

    def transmittance(self, a: PathAmounts) -> np.ndarray:
        return np.exp(-self.tau(a))
