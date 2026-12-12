"""Night-sky radiance for the SWIR: OH airglow and moonlight.  APPROXIMATE, user-scalable.

Airglow.  The OH Meinel bands near 87 km dominate the night sky from 1.0 to 1.8 um. The zenith radiance
above the atmosphere is built from three broadband surface brightnesses typical of dark sites,
J = 15.9, H = 14.0 and Ks = 15.0 mag arcsec^-2 (airglow only; the model adds the thermal sky
separately), converted with the Vega zero points of Cohen, Wheaton & Megeath (2003, AJ 126, 1090):
3.129e-9 (J, 1.25 um), 1.133e-9 (H, 1.65 um) and 4.283e-10 (Ks, 2.15 um) W m^-2 um^-1, and
1 arcsec^2 = 2.3504e-11 sr. Between the three bands the spectrum is interpolated linearly through a few
shape points (below). The broadband magnitudes are round numbers in the range reported by e.g. Maihara et
al. (1993, PASP 105, 940); they were NOT re-derived or compared with a measurement here, vary by a factor
of 2-3 with site, season and hour of night, and the line structure inside the bands is not resolved.
The ``site.airglow_scale`` control multiplies the whole spectrum.

Geometry.  The layer is thin and high, so the slant brightening is the van Rhijn factor
V(z) = [1 - (R / (R + h))^2 sin^2 z]^-1/2 with R = 6371 km, h = 87 km and z the zenith angle; the light
reaches the sensor attenuated by the atmosphere's transmittance along the line of sight.

Moonlight.  Direct moonlight on the ground only (no scattered moon sky). The full-moon irradiance
normal to the beam above the atmosphere is taken as 2.4e-6 of the solar value (a full-moon ground
illuminance of about 0.27 lux against about 1.3e5 lux for the sun, with about 13 % extinction at moderate
elevation), solar in spectral shape, and the phase dependence is Krisciunas & Schaefer (1991, PASP 103,
1033): 10^(-0.4 (0.026 |a| + 4e-9 a^4)) with a the lunar phase angle in degrees (0 = full).
"""
from __future__ import annotations

import numpy as np

ARCSEC2_SR = (np.pi / (180.0 * 3600.0)) ** 2           # 2.3504e-11 sr
AIRGLOW_MAG = {"J": 15.9, "H": 14.0, "Ks": 15.0}
VEGA_W_M2_UM = {"J": 3.129e-9, "H": 1.133e-9, "Ks": 4.283e-10}      # Cohen et al. (2003)
#: spectral shape points: (wavelength um, fraction of the J, H or Ks band radiance)
AIRGLOW_SHAPE = [(0.80, "J", 0.0), (0.90, "J", 0.4), (1.00, "J", 0.8), (1.25, "J", 1.0), (1.45, "H", 0.7),
                 (1.60, "H", 1.0), (1.75, "H", 1.0), (1.80, "H", 0.2), (2.00, "Ks", 1.0), (2.50, "Ks", 1.0),
                 (2.60, "Ks", 0.0)]
AIRGLOW_HEIGHT_KM = 87.0
R_EARTH_KM = 6371.0
MOON_FULL_RATIO = 2.4e-6


def mag_to_radiance_w_m2_sr_um(band: str, mag: float | None = None) -> float:
    """Surface brightness in mag arcsec^-2 to radiance [W m^-2 sr^-1 um^-1]."""
    m = AIRGLOW_MAG[band] if mag is None else mag
    return VEGA_W_M2_UM[band] * 10.0 ** (-0.4 * m) / ARCSEC2_SR


def airglow_radiance_um(lam_um: np.ndarray) -> np.ndarray:
    """Zenith airglow radiance above the atmosphere [W m^-2 sr^-1 um^-1] at the default scale."""
    lam = np.asarray(lam_um, float)
    pts_l = np.array([p[0] for p in AIRGLOW_SHAPE])
    pts_L = np.array([p[2] * mag_to_radiance_w_m2_sr_um(p[1]) for p in AIRGLOW_SHAPE])
    return np.interp(lam, pts_l, pts_L, left=0.0, right=0.0)


def airglow_radiance_nu(nu_cm: np.ndarray, scale: float = 1.0) -> np.ndarray:
    """Zenith airglow radiance above the atmosphere [W m^-2 sr^-1 (cm^-1)^-1] (per um times lam^2 / 1e4)."""
    nu = np.asarray(nu_cm, float)
    lam = 1e4 / nu
    return scale * airglow_radiance_um(lam) * lam ** 2 * 1e-4


def van_rhijn(elevation_deg: float) -> float:
    z = np.radians(90.0 - float(elevation_deg))
    return float(1.0 / np.sqrt(1.0 - (R_EARTH_KM / (R_EARTH_KM + AIRGLOW_HEIGHT_KM)) ** 2 * np.sin(z) ** 2))


def moon_phase_factor(illuminated_fraction: float) -> float:
    """Relative lunar irradiance (1 = full) for an illuminated fraction 0..1 of the disc."""
    f = float(np.clip(illuminated_fraction, 0.0, 1.0))
    alpha = np.degrees(np.arccos(2.0 * f - 1.0))          # phase angle: 0 full, 180 new
    return float(10.0 ** (-0.4 * (0.026 * alpha + 4e-9 * alpha ** 4)))
