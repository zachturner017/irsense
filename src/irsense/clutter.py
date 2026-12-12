"""Structured background clutter: the part of the background that detection filtering cannot average away.

Model (illustrative, not fitted to measurements)
------------------------------------------------
The background radiance varies in space as a stationary isotropic random field with the power spectrum

    S(f) = sigma^2 * C * (1 + (2 pi f theta_c)^2)^(-p/2),   C = 2 pi theta_c^2 (p - 2),   p > 2,

where f is the angular spatial frequency [cycles/rad] and theta_c = L_c / R the correlation angle of a
ground correlation length L_c seen from range R.  C normalises the field so that the integral of S over
all f (two-dimensional) is sigma^2: ``sigma`` is the rms variation at resolutions much finer than L_c.
This is a Matern-type spectrum; p ~ 3 is typical of natural scenes, larger p is smoother.  A power-law
background spectrum with an outer scale is the standard description of natural clutter
(e.g. Schmieder & Weathersby, "Detection performance in clutter with variable resolution", IEEE Trans.
Aerosp. Electron. Syst. AES-19, 1983; Ben-Yosef et al., Appl. Opt. 1980s).

What the detector sees is that field seen through the system MTF T(f) (optics, turbulence, pixel) and a
background-removing filter, here a Gaussian-weighted local mean of standard deviation s subtracted from
each pixel: H(f) = T(f) (1 - exp(-2 pi^2 s^2 f^2)).  The filtered clutter variance is

    sigma_f^2 = int S(f) |H(f)|^2 d^2f = int_0^inf 2 pi f S(f) |H(f)|^2 df.

It is *static*: averaging frames does not reduce it, and it scales with the signal, so a larger aperture
or longer integration does not help.  Sampling (aliasing), anisotropy, ground foreshortening and the
non-Gaussian tails of real clutter are not modelled.
"""
from __future__ import annotations

import numpy as np

N_FREQ = 160


def variance_fraction_below(f_max_cyc_rad: float, theta_c_rad: float, p: float) -> float:
    """Closed form: fraction of the field variance at frequencies below ``f_max`` (no filter, T = 1).

    int_0^fmax 2 pi f S(f) df / sigma^2 = 1 - (1 + (2 pi f_max theta_c)^2)^(-(p-2)/2).
    """
    u = 2.0 * np.pi * f_max_cyc_rad * theta_c_rad
    return float(1.0 - (1.0 + u * u) ** (-(p - 2.0) / 2.0))


def filtered_fraction(theta_c_rad: float, p: float, mtf, ifov_rad: float, window_sigma_rad: float,
                      f_max_cyc_rad: float | None = None) -> float:
    """rms of the filtered clutter relative to ``sigma`` (the quantity sigma_f / sigma).

    ``mtf(f)`` is the system MTF at angular frequency f [cycles/rad]; ``window_sigma_rad`` is the standard
    deviation s of the Gaussian local-mean kernel (0 means no background removal: H = T).
    """
    f_hi = 1.0 / ifov_rad if f_max_cyc_rad is None else f_max_cyc_rad      # twice Nyquist: the MTF kills the rest
    f_lo = min(f_hi * 1e-6, 1.0 / (200.0 * theta_c_rad))
    f = np.geomspace(f_lo, f_hi, N_FREQ)
    c = 2.0 * np.pi * theta_c_rad ** 2 * (p - 2.0)
    s = c * (1.0 + (2.0 * np.pi * f * theta_c_rad) ** 2) ** (-p / 2.0)
    t = np.asarray(mtf(f), float)
    h = t if window_sigma_rad <= 0 else t * (1.0 - np.exp(-2.0 * np.pi ** 2 * window_sigma_rad ** 2 * f ** 2))
    integrand = 2.0 * np.pi * f * s * h * h * f                                   # d f = f d ln f
    var = np.trapezoid(integrand, np.log(f))
    if f_lo > 0:                                                                  # field below f_lo (T = 1, filtered out)
        var += 0.0 if window_sigma_rad > 0 else variance_fraction_below(f_lo, theta_c_rad, p)
    return float(np.sqrt(max(var, 0.0)))
