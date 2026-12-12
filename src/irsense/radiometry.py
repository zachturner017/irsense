"""Radiometric primitives on a uniform wavenumber grid.

Conventions
-----------
* Master spectral axis is wavenumber ``nu`` in cm^-1 (the native axis of the
  LBLRTM-fitted molecular band model).  ``lam_um = 1e4 / nu``.
* Spectral radiance is per unit wavenumber: W m^-2 sr^-1 (cm^-1)^-1.
* Photon radiance is per unit wavenumber: photons s^-1 m^-2 sr^-1 (cm^-1)^-1.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

H = 6.62607015e-34        # J s
C = 299792458.0           # m/s
KB = 1.380649e-23         # J/K
SIGMA = 5.670374419e-8    # W m^-2 K^-4
T_SUN = 5772.0            # K (effective photospheric temperature)
OMEGA_SUN = 6.794e-5      # sr (mean solid angle of the solar disc)


@dataclass(frozen=True)
class SpectralGrid:
    """Uniform wavenumber grid shared by every module."""
    nu: np.ndarray            # cm^-1

    @property
    def lam_um(self) -> np.ndarray:
        return 1.0e4 / self.nu

    @property
    def dnu(self) -> float:
        return float(self.nu[1] - self.nu[0])

    def integrate(self, y: np.ndarray, axis: int = -1) -> np.ndarray:
        """Trapezoidal integral over wavenumber (result in units of y * cm^-1)."""
        return np.trapezoid(y, self.nu, axis=axis)


def make_grid(nu_min: float = 710.0, nu_max: float = 5010.0, dnu: float = 5.0) -> SpectralGrid:
    n = int(round((nu_max - nu_min) / dnu)) + 1
    return SpectralGrid(nu_min + dnu * np.arange(n))


def planck_nu(nu_cm: np.ndarray, T) -> np.ndarray:
    """Blackbody spectral radiance per cm^-1 [W m^-2 sr^-1 (cm^-1)^-1].

    ``T`` may be a scalar or an array; the result broadcasts as ``T[..., None] x nu``
    when T is an array.
    """
    nu_m = np.asarray(nu_cm, dtype=float) * 100.0          # m^-1
    T = np.asarray(T, dtype=float)
    if T.ndim:
        T = T[..., None]
    x = np.clip(H * C * nu_m / (KB * T), 1e-12, 700.0)
    L_per_m = 2.0 * H * C**2 * nu_m**3 / np.expm1(x)       # per m^-1
    return L_per_m * 100.0                                 # per cm^-1


def to_photons(L_nu: np.ndarray, nu_cm: np.ndarray) -> np.ndarray:
    """Convert spectral radiance [W/...] to photon radiance [photons/s/...]."""
    return L_nu / (H * C * np.asarray(nu_cm) * 100.0)


def planck_photon_nu(nu_cm: np.ndarray, T) -> np.ndarray:
    return to_photons(planck_nu(nu_cm, T), nu_cm)


_SOLAR = None


def _solar_table():
    global _SOLAR
    if _SOLAR is None:
        from .atmosphere import DATA_DIR
        d = np.load(DATA_DIR / "solar_exo.npz")
        _SOLAR = (d["lam_nm"].astype(float), d["E_w_m2_nm"].astype(float))
    return _SOLAR


def solar_exo_irradiance_nu(nu_cm: np.ndarray, earth_sun_factor: float = 1.0) -> np.ndarray:
    """Exo-atmospheric solar spectral irradiance [W m^-2 (cm^-1)^-1].

    0.28-4.0 um: the tabulated extraterrestrial spectrum of ASTM G173-03 (NREL; derived from SMARTS 2.9.2),
    read from ``data/solar_exo.npz`` [W m^-2 nm^-1 at 1 AU] and converted with E_nu = E_lambda 1e7 / nu^2
    (lambda = 1e7/nu nm, so |d lambda / d nu| = 1e7/nu^2 nm per cm^-1). Beyond 4.0 um (nu < 2500 cm^-1) the
    spectrum continues as the 5772 K blackbody scaled by the solid angle of the solar disc and by the
    ratio of table to blackbody in the 3.8-4.0 um band, so the join has no step. ``earth_sun_factor`` is
    (1 AU / r)^2 (:func:`earth_sun_factor`).
    """
    nu = np.asarray(nu_cm, dtype=float)
    lam_nm, E_lam = _solar_table()
    out = np.interp(1e7 / nu, lam_nm, E_lam) * 1e7 / nu ** 2
    tail = nu < 1e7 / lam_nm[-1]
    if np.any(tail):
        j = (lam_nm >= 3800.0)
        nu_j = 1e7 / lam_nm[j]
        k = np.trapezoid(E_lam[j] * 1e7 / nu_j ** 2, nu_j) / np.trapezoid(planck_nu(nu_j, T_SUN) * OMEGA_SUN, nu_j)
        out = np.where(tail, planck_nu(nu, T_SUN) * OMEGA_SUN * k, out)
    return out * earth_sun_factor


def earth_sun_factor(day_of_year: float) -> float:
    return 1.0 + 0.033 * np.cos(2.0 * np.pi * (day_of_year - 3.0) / 365.0)


def band_radiance(grid: SpectralGrid, L_nu: np.ndarray, weight: np.ndarray | None = None) -> np.ndarray:
    """In-band radiance [W m^-2 sr^-1] (optionally weighted by a spectral response)."""
    w = 1.0 if weight is None else weight
    return grid.integrate(L_nu * w)


def dL_dT_band(grid: SpectralGrid, weight: np.ndarray | None, T: float = 300.0, dT: float = 0.5) -> float:
    """Band-integrated radiance derivative dL/dT [W m^-2 sr^-1 K^-1] (central difference)."""
    lo = band_radiance(grid, planck_nu(grid.nu, T - dT), weight)
    hi = band_radiance(grid, planck_nu(grid.nu, T + dT), weight)
    return float((hi - lo) / (2 * dT))
