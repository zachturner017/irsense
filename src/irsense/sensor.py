"""Image-plane target sampling (PSF x pixel aperture x phase) and TTP task performance."""
from __future__ import annotations

from functools import lru_cache

import numpy as np


@lru_cache(maxsize=32)
def _freq_grid(N: int, dx: float):
    """Spatial-frequency grid of an N x N tile with sample spacing ``dx`` [rad].

    Returns (fx, fy, unique radii, inverse index): the radial OTF is evaluated once per distinct
    radius (about 1/8 of the N^2 points, by symmetry) and scattered back, which gives exactly the
    same values as evaluating it on every point.
    """
    f = np.fft.fftfreq(N, d=dx)
    fx, fy = np.meshgrid(f, f)
    radii, inverse = np.unique(np.hypot(fx, fy), return_inverse=True)
    c = (np.arange(N) - N / 2 + 0.5) * dx                     # pixel-centre coordinates of the tile
    for a in (f, radii, inverse, c):
        a.setflags(write=False)
    return f, radii, inverse.reshape(fx.shape), c


def peak_pixel_fraction(theta_w: float, theta_h: float, ifov: float, otf_radial, *, smear_rad: float = 0.0,
                        active_width: float = 1.0, phase_mode: str = "mean", return_field: bool = False,
                        exp_smear_rad: float = 0.0):
    """Fraction of a pixel's response that comes from the target, at the brightest pixel.

    The target is a rectangle of angular size (theta_w x theta_h) [rad] on a uniform background.
    The scene is blurred by the radial OTF ``otf_radial(nu_cyc_per_rad)``, an along-x smear
    and the pixel aperture, then sampled on the detector grid for every sub-pixel phase.
    ``exp_smear_rad`` adds the along-x exponential smear of a thermal detector's time constant.
    """
    n_t = max(theta_w, theta_h) / ifov
    if n_t > 90:                     # resolved: centre of target is uncontaminated by blur
        return (1.0, None) if return_field else 1.0
    tile = int(np.clip(2 ** int(np.ceil(np.log2(max(n_t * 1.6 + 8, 16)))), 16, 128))
    os_ = 4 if tile <= 64 else 2
    N = tile * os_
    dx = ifov / os_
    f, radii, inverse, c = _freq_grid(N, dx)
    otf = np.asarray(otf_radial(radii))[inverse]
    # separable factors evaluated on the 1-D axis and broadcast (fx varies along columns, fy along rows)
    pix = np.abs(np.sinc(f * ifov * active_width))
    otf = otf * np.abs(np.sinc(f * smear_rad))[None, :] * pix[None, :] * pix[:, None]
    if exp_smear_rad > 0:
        otf = otf / np.sqrt(1.0 + (2.0 * np.pi * f * exp_smear_rad) ** 2)[None, :]
    mask = ((np.abs(c)[None, :] <= theta_w / 2) & (np.abs(c)[:, None] <= theta_h / 2)).astype(float)
    img = np.fft.ifft2(np.fft.fft2(mask) * otf).real
    peaks = np.array([img[a::os_, b::os_].max() for a in range(os_) for b in range(os_)])
    peaks = np.clip(peaks, 0.0, 1.0)
    val = {"mean": peaks.mean(), "worst": peaks.min(), "best": peaks.max()}[phase_mode]
    return (float(val), img[::os_, ::os_]) if return_field else float(val)


def ttp_probability(snr_full: float, mtf_fn, ifov: float, area_tgt_m2: float, range_km: float,
                    v50: float, snr_thr: float, xi_max: float | None = None) -> tuple[float, float]:
    """Simplified TTP metric.  Returns (N_resolved_cycles, P_task).

    integrand sqrt(C_tgt/CTF_sys(xi)) with C_tgt/CTF_sys = SNR_full * MTF(xi) / snr_thr, integrated over
    the band where the ratio exceeds 1, up to the detector Nyquist frequency [cycles/mrad].
    """
    nyq = 1.0 / (2.0 * ifov) / 1e3                      # cycles/mrad
    xi_hi = nyq if xi_max is None else min(nyq, xi_max)
    xi = np.linspace(1e-3, xi_hi, 400)                  # cycles/mrad
    ratio = snr_full * mtf_fn(xi * 1e3) / snr_thr
    integrand = np.where(ratio > 1.0, np.sqrt(np.maximum(ratio, 0)), 0.0)
    ttp = np.trapezoid(integrand, xi)
    n_res = ttp * np.sqrt(area_tgt_m2) / range_km
    r = n_res / v50
    e = 1.51 + 0.24 * r
    p = r ** e / (1.0 + r ** e)
    return float(n_res), float(p)
