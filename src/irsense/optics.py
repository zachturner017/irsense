"""Optical transfer function components (all in angular spatial frequency, cycles/rad)."""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from .config import OpticsCfg


@lru_cache(maxsize=16)
def _annular_otf_table(eps_obs: float, n: int = 1024, dpx: int = 256):
    """Diffraction-limited OTF of a circular aperture with central obscuration ``eps_obs``,
    obtained as the pupil autocorrelation (FFT), sampled on s = nu/nu_c in [0, 1]."""
    y, x = np.mgrid[:n, :n] - n // 2
    r = np.hypot(x, y) / (dpx / 2.0)
    pupil = ((r <= 1.0) & (r >= eps_obs)).astype(float)
    F = np.fft.fft2(pupil)
    ac = np.fft.ifft2(np.abs(F) ** 2).real
    ac /= ac[0, 0]
    prof = ac[0, : dpx + 1]
    return np.linspace(0.0, 1.0, dpx + 1), prof


def mtf_diffraction(nu_ang, lam_um: float, D_m: float, eps_obs: float = 0.0):
    nu_c = D_m / (lam_um * 1e-6)
    s = np.clip(np.abs(nu_ang) / nu_c, 0.0, 1.0)
    if eps_obs <= 0:       # analytic circular aperture
        return (2.0 / np.pi) * (np.arccos(s) - s * np.sqrt(1.0 - s * s))
    xs, prof = _annular_otf_table(round(float(eps_obs), 3))
    return np.interp(s, xs, prof)


def mtf_wfe(nu_ang, lam_um: float, D_m: float, w_rms_waves: float):
    """Shannon / Hopkins approximation for rms wavefront error (valid for W <~ 0.18 waves)."""
    s = np.clip(np.abs(nu_ang) / (D_m / (lam_um * 1e-6)), 0, 1)
    return np.clip(1.0 - (w_rms_waves / 0.18) ** 2 * (1.0 - 4.0 * (s - 0.5) ** 2), 0.0, 1.0)


def mtf_jitter(nu_ang, sigma_rad: float):
    return np.exp(-2.0 * (np.pi * sigma_rad * nu_ang) ** 2)


def mtf_smear(nu_ang, smear_rad: float):
    return np.abs(np.sinc(nu_ang * smear_rad))


def mtf_exponential_smear(nu_ang, blur_rad: float):
    """MTF of a single-pole (exponential) temporal response swept across the scene.

    A thermal detector with time constant tau viewing a scene moving at angular rate w has an
    exponential line-spread function of length L = w tau; its MTF is
    |1 / (1 + j 2 pi nu L)| = 1 / sqrt(1 + (2 pi nu L)^2)  (Holst, *Electro-Optical Imaging System
    Performance*, 5th ed., sec. 10.6; Kruse, *Uncooled Thermal Imaging*, ch. 2).
    """
    if blur_rad <= 0:
        return np.ones_like(np.asarray(nu_ang, dtype=float))
    return 1.0 / np.sqrt(1.0 + (2.0 * np.pi * np.asarray(nu_ang, dtype=float) * blur_rad) ** 2)


def mtf_pixel(nu_ang, ifov_rad: float, active_fraction_width: float = 1.0):
    return np.abs(np.sinc(nu_ang * ifov_rad * active_fraction_width))


def mtf_turbulence(nu_ang, lam_um: float, r0_m: float, D_m: float, long_exposure: bool = True):
    """Fried (1966) turbulence MTF."""
    if not np.isfinite(r0_m):
        return np.ones_like(nu_ang, dtype=float)
    lam = lam_um * 1e-6
    x = lam * np.abs(nu_ang)
    expo = 3.44 * (x / r0_m) ** (5.0 / 3.0)
    if not long_exposure:
        expo = expo * np.clip(1.0 - (x / D_m) ** (1.0 / 3.0), 0.0, 1.0)
    return np.exp(-expo)


class Optics:
    def __init__(self, cfg: OpticsCfg, pitch_um: float):
        self.cfg = cfg
        self.D = cfg.aperture_diameter_m
        self.f = cfg.focal_length_m
        self.fnum = self.f / self.D
        self.ifov = pitch_um * 1e-6 / self.f                   # rad
        self.fov_unit = self.ifov

    @property
    def omega_eff(self) -> float:
        """Solid angle of the cone seen by a pixel, reduced by the central obscuration [sr]."""
        om = np.pi / (1.0 + 4.0 * self.fnum ** 2)
        return om * (1.0 - self.cfg.obscuration_ratio ** 2)

    def mtf_system(self, nu, lam_samples, lam_weights, *, r0_by_lam, t_int_s: float, pixel_active: float,
                   include_pixel=True, long_exposure=True, exp_smear_rad: float = 0.0):
        """Polychromatic system MTF (optics x wfe x jitter x smear x turbulence x pixel).

        ``exp_smear_rad`` adds the exponential-smear MTF of a thermal detector's time constant
        (blur length = LOS rate x time constant); zero leaves the result unchanged."""
        c = self.cfg
        lam_c = float(np.sum(lam_samples * lam_weights))
        m = np.zeros_like(nu, dtype=float)
        for lam, w, r0 in zip(lam_samples, lam_weights, r0_by_lam):
            wfe = c.wfe_rms_waves_at_band_center * lam_c / lam
            m += w * (mtf_diffraction(nu, lam, self.D, c.obscuration_ratio) * mtf_wfe(nu, lam, self.D, wfe)
                      * mtf_turbulence(nu, lam, r0, self.D, long_exposure))
        m *= mtf_jitter(nu, c.jitter_urad_rms * 1e-6)
        m *= mtf_smear(nu, c.los_rate_urad_s * 1e-6 * t_int_s)
        if exp_smear_rad > 0:
            m *= mtf_exponential_smear(nu, exp_smear_rad)
        if include_pixel:
            m *= mtf_pixel(nu, self.ifov, pixel_active)
        return m
