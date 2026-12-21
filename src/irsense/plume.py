"""Glowing gas: the hot-gas emission of a breath plume (Wyrmsight Chapter 4, E3, the Ember wyrm). ILLUSTRATIVE.

A hot plume of combustion gas does not glow like a grey body. It emits in the vibration bands of its molecules: carbon
dioxide's asymmetric stretch near 4.3 µm (band centre 2349 cm⁻¹, R-branch head near 2397 cm⁻¹) and water's
stretching bands near 2.7 µm (about 3650–3760 cm⁻¹). Its spectral emissivity is

    eps(nu) = 1 - exp(-k(nu)),   k(nu) = k_CO2 g_CO2(nu, T) + k_H2O g_H2O(nu, T),

with each band a one-sided or two-sided Gaussian of unit peak and the peak optical depths k given. Hot gas fills
lines that cold gas leaves empty (hot bands and high rotational levels), so a hot band is wider than the same band in
the cold air, and mostly on its long-wave side; the widths here grow as sqrt(T / 1000 K):

- CO₂: flat from the 2349 cm⁻¹ centre to the band head at 2397 cm⁻¹, falling over 20 cm⁻¹ on the short-wave side
  (the "blue spike" near 4.15 µm) and over 110 sqrt(T/1000) cm⁻¹ on the long-wave side (the "red spike" wing,
  4.4–4.7 µm). The cold air's own CO₂ absorbs the band centre within a few kilometres, so only the wings arrive;
- H₂O: centred at 3700 cm⁻¹ with a half-width of 120 sqrt(T/1000) cm⁻¹ each side.

The plume's spectral intensity is ``eps(nu) A_plume B(nu, T_plume)``, added to the body's grey-body intensity (the
plume is taken beside the body, not in front of it). On the engine's 5 cm⁻¹ band-model grid this shows the band
emission and the loss of its centre over a long path only in a simplified way; band shapes and widths are modelling
choices, not fitted to line-by-line data or measurements, so every result that uses it is tagged illustrative.
"""
from __future__ import annotations

import numpy as np

from .radiometry import planck_nu

CO2_CENTRE_CM = 2349.0
CO2_HEAD_CM = 2397.0
CO2_BLUE_WIDTH_CM = 20.0
CO2_RED_WIDTH_CM = 110.0       # at 1000 K
H2O_CENTRE_CM = 3700.0
H2O_WIDTH_CM = 120.0           # at 1000 K
T_REF_K = 1000.0


def band_depth(nu_cm: np.ndarray, T_k: float, co2_depth: float, h2o_depth: float) -> np.ndarray:
    """Optical depth k(nu) of the plume (unit-peak band shapes times the peak depths)."""
    nu = np.asarray(nu_cm, float)
    s = np.sqrt(T_k / T_REF_K)
    red = CO2_RED_WIDTH_CM * s
    g_co2 = np.where(nu <= CO2_CENTRE_CM, np.exp(-((nu - CO2_CENTRE_CM) / red) ** 2),
                     np.where(nu <= CO2_HEAD_CM, 1.0, np.exp(-((nu - CO2_HEAD_CM) / CO2_BLUE_WIDTH_CM) ** 2)))
    g_h2o = np.exp(-((nu - H2O_CENTRE_CM) / (H2O_WIDTH_CM * s)) ** 2)
    return co2_depth * g_co2 + h2o_depth * g_h2o


def emissivity(nu_cm: np.ndarray, T_k: float, co2_depth: float, h2o_depth: float) -> np.ndarray:
    """Spectral emissivity 1 - exp(-k): 0 outside the bands, at most 1 (an optically thick band is a blackbody there)."""
    return -np.expm1(-band_depth(nu_cm, T_k, co2_depth, h2o_depth))


def intensity_nu(nu_cm: np.ndarray, T_k: float, area_m2: float, co2_depth: float, h2o_depth: float) -> np.ndarray:
    """Spectral intensity of the plume [W sr^-1 (cm^-1)^-1]: eps(nu) A B(nu, T)."""
    return emissivity(nu_cm, T_k, co2_depth, h2o_depth) * area_m2 * planck_nu(np.asarray(nu_cm, float), T_k)
