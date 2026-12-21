"""Pure radiometry the game shows the player: every number on a reference card, a worked example, a slice table or a
lesson plot comes from these functions, which call the engine's own Planck function (``irsense.radiometry``).

Nothing here is typed in: the Wien constant is the measured peak of ``planck_nu`` turned into a per-wavelength curve,
not the textbook 2898 µm·K, so a card and the engine can never disagree.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from ..radiometry import SIGMA, planck_nu

BAND_FRACTION_STEP_CM = 0.25        # wavenumber step of the band-emission integral (converged to < 1e-6 relative)


def band_emission_fraction(lambda_min_um: float, lambda_max_um: float, temperature_k: float) -> float:
    """Share of a blackbody's total emission between two wavelengths: ∫ B_ν dν over the band / (σ T⁴ / π).

    ``radiometry.planck_nu`` integrated with Simpson's rule on a 0.25 cm⁻¹ grid; the total is Stefan-Boltzmann.
    """
    from scipy.integrate import simpson
    lo, hi = 1e4 / lambda_max_um, 1e4 / lambda_min_um
    n = max(int(math.ceil((hi - lo) / BAND_FRACTION_STEP_CM)), 2) | 1      # odd number of samples
    nu = np.linspace(lo, hi, n)
    return float(simpson(planck_nu(nu, temperature_k), x=nu) / (SIGMA * temperature_k ** 4 / math.pi))


def spectral_radiance_um(lambda_um, temperature_k: float):
    """Blackbody radiance per µm of wavelength [W m⁻² sr⁻¹ µm⁻¹]: B_λ = B_ν · ν² / 10⁴ with ν = 10⁴/λ in cm⁻¹."""
    lam = np.asarray(lambda_um, dtype=float)
    nu = 1e4 / lam
    return planck_nu(nu, temperature_k) * nu ** 2 / 1e4


def peak_wavelength_um(temperature_k: float) -> float:
    """Wavelength where B_λ(T) peaks, found by maximising :func:`spectral_radiance_um` (bounded Brent search)."""
    from scipy.optimize import minimize_scalar
    if not temperature_k > 0:
        raise ValueError("temperature must be positive")
    guess = wien_constant_um_k() / temperature_k
    res = minimize_scalar(lambda lam: -float(spectral_radiance_um(lam, temperature_k)),
                          bounds=(0.5 * guess, 2.0 * guess), method="bounded", options=dict(xatol=1e-9 * guess))
    return float(res.x)


@lru_cache(maxsize=1)
def wien_constant_um_k() -> float:
    """b in λ_peak = b / T, measured from the engine's Planck function at 1000 K (b does not depend on T)."""
    from scipy.optimize import minimize_scalar
    res = minimize_scalar(lambda lam: -float(spectral_radiance_um(lam, 1000.0)), bounds=(1.0, 6.0), method="bounded",
                          options=dict(xatol=1e-12))
    return float(res.x) * 1000.0


def emission_slices(temperature_k: float, from_um: float, to_um: float, step_um: float) -> list[dict]:
    """A slice table: the share of total emission in each ``step_um``-wide slice from ``from_um`` to ``to_um``."""
    n = int(round((to_um - from_um) / step_um))
    if n < 1 or not math.isclose(from_um + n * step_um, to_um, rel_tol=0, abs_tol=1e-9):
        raise ValueError("the table range must be a whole number of slices")
    edges = [from_um + i * step_um for i in range(n + 1)]
    return [dict(lo_um=lo, hi_um=hi, fraction=band_emission_fraction(lo, hi, temperature_k))
            for lo, hi in zip(edges[:-1], edges[1:])]


@lru_cache(maxsize=1)
def airy_factor() -> float:
    """The 2.44 in d = 2.44 λ F#: twice the first zero of the Airy pattern, j₁,₁ / π (Bessel J₁'s first root)."""
    from scipy.special import jn_zeros
    return float(2 * jn_zeros(1, 1)[0] / math.pi)


def airy_diameter_um(wavelength_um: float, f_number: float) -> float:
    """Diameter of the diffraction blur spot to its first dark ring: d = 2.44 λ F# (µm when λ is in µm)."""
    if not (wavelength_um > 0 and f_number > 0):
        raise ValueError("wavelength and F-number must be positive")
    return airy_factor() * wavelength_um * f_number


def fill_time_ms(full_well_e: float, e_per_ms: float) -> float:
    """Milliseconds a steady charge of ``e_per_ms`` electrons a millisecond takes to fill a cup of ``full_well_e``."""
    if not (full_well_e > 0 and e_per_ms > 0):
        raise ValueError("the cup and the charge must be positive")
    return full_well_e / e_per_ms


# Formulas an equation card may name: id -> (function, argument names). Worked examples and the check that every
# equation can be evaluated use this table.
FORMULAS = {
    "peak_wavelength_um": (peak_wavelength_um, ("temperature_k",)),
    "band_emission_fraction": (band_emission_fraction, ("lambda_min_um", "lambda_max_um", "temperature_k")),
    "airy_diameter_um": (airy_diameter_um, ("wavelength_um", "f_number")),
    "fill_time_ms": (fill_time_ms, ("full_well_e", "e_per_ms")),
}


def evaluate(formula: str, args: dict) -> float:
    fn, names = FORMULAS[formula]
    return fn(**{k: float(args[k]) for k in names})
