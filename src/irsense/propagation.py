"""Path radiative transfer: molecular band model x aerosol/fog/rain/cloud extinction,
thermal path radiance, optional single-scatter solar path radiance, sky radiance,
and optical-turbulence (Fried parameter) integrals.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.interpolate import interp1d

from . import atmosphere as atm
from .radiometry import SpectralGrid, planck_nu


# --------------------------------------------------------------------------- weather
@dataclass
class CloudLayer:
    base_km: float
    top_km: float
    ext_km1: float = 45.0        # gray extinction [1/km] (~0.3 g/m^3, r_eff 10 um)
    omega: float = 0.5           # single-scatter albedo (absorbing share = 1 - omega)


@dataclass
class Hydrometeors:
    """Non-molecular extinction sources along the line of sight."""
    visibility_km: float = 23.0                 # meteorological range at 0.55 um (haze)
    aerosol_scale_height_km: float = 1.2
    free_trop_ext550_km1: float = 0.015
    free_trop_scale_height_km: float = 4.0
    omega_aerosol: float = 0.6
    fog_visibility_km: float | None = None      # shallow ground fog (None = no fog)
    fog_depth_km: float = 0.1
    omega_fog: float = 0.5
    rain_rate_mm_hr: float = 0.0
    rain_top_km: float = 2.0
    omega_rain: float = 0.5
    cloud_layers: list[CloudLayer] = field(default_factory=list)
    solar_path_scatter: bool = True
    hg_asymmetry: float = 0.7


def kim_q(V_km: float) -> float:
    """Kim (2001) size-distribution exponent for aerosol/fog extinction ~ lambda^-q."""
    if V_km > 50:
        return 1.6
    if V_km > 6:
        return 1.3
    if V_km > 1:
        return 0.16 * V_km + 0.34
    if V_km > 0.5:
        return V_km - 0.5
    return 0.0


def marshall_palmer_ext(rain_rate_mm_hr: float, q_ext: float = 2.0) -> float:
    """Rain extinction [1/km] from a Marshall-Palmer drop-size distribution (geometric optics).

    N(D) = 8000 exp(-4.1 R^-0.21 D) m^-3 mm^-1;  beta = Q_ext * integral N(D) pi D^2/4 dD.
    Reproduces beta ~ 0.365 R^0.63 km^-1.
    """
    if rain_rate_mm_hr <= 0:
        return 0.0
    lam = 4.1 * rain_rate_mm_hr ** -0.21                       # 1/mm
    area_m2_per_m3 = (np.pi / 4.0) * 8000.0 * 2.0 / lam ** 3 * 1e-6   # m^2/m^3 = 1/m
    return float(q_ext * area_m2_per_m3 * 1000.0)              # 1/km


def _edge(z, top, width=0.02):
    return 0.5 * (1.0 - np.tanh((z - top) / width))


def hydrometeor_extinction(h: Hydrometeors, z_km: np.ndarray, lam_um: np.ndarray):
    """Return (beta_ext, beta_abs, beta_sca) each of shape (n_layers, n_nu) in 1/km."""
    z = np.asarray(z_km)[:, None]
    lam = np.asarray(lam_um)[None, :]
    V = h.visibility_km
    b550 = 3.912 / V
    b_ft = h.free_trop_ext550_km1
    b_bl = max(b550 - b_ft, 0.0)
    q = kim_q(V)
    shape_lam = (lam / 0.55) ** (-q)
    shape_ft = (lam / 0.55) ** (-1.3)
    b_aer = (b_bl * np.exp(-z / h.aerosol_scale_height_km) * shape_lam +
             b_ft * np.exp(-z / h.free_trop_scale_height_km) * shape_ft)
    comps = [(b_aer, h.omega_aerosol)]
    if h.fog_visibility_km:
        qf = kim_q(h.fog_visibility_km)
        comps.append(((3.912 / h.fog_visibility_km) * (lam / 0.55) ** (-qf) * _edge(z, h.fog_depth_km), h.omega_fog))
    if h.rain_rate_mm_hr > 0:
        comps.append((marshall_palmer_ext(h.rain_rate_mm_hr) * _edge(z, h.rain_top_km, 0.1) * np.ones_like(lam), h.omega_rain))
    for c in h.cloud_layers:
        prof = (_edge(z, c.top_km) - _edge(z, c.base_km)) * c.ext_km1 * np.ones_like(lam)
        comps.append((np.maximum(prof, 0.0), c.omega))
    ext = sum(b for b, _ in comps)
    sca = sum(b * w for b, w in comps)
    return ext, ext - sca, sca


# --------------------------------------------------------------------------- engine
@dataclass
class PathSpectra:
    """Spectral path quantities at every node of the discretised path."""
    s_km: np.ndarray
    z_km: np.ndarray
    tau_total: np.ndarray        # (n_nodes, n_nu) transmittance sensor -> node
    tau_mol: np.ndarray
    L_path: np.ndarray           # (n_nodes, n_nu) path radiance [W m^-2 sr^-1 (cm^-1)^-1]
    L_path_scatter: np.ndarray   # solar single-scatter contribution (already included in L_path)

    def at_range(self, range_km) -> tuple[np.ndarray, np.ndarray]:
        """Interpolate (transmittance, path radiance) to arbitrary ranges (rows = ranges)."""
        r = np.atleast_1d(np.asarray(range_km, dtype=float))
        f1 = interp1d(self.s_km, self.tau_total, axis=0, assume_sorted=True)
        f2 = interp1d(self.s_km, self.L_path, axis=0, assume_sorted=True)
        return f1(r), f2(r)


_BAND = None


def band_model() -> atm.MolecularBandModel:
    global _BAND
    if _BAND is None:
        _BAND = atm.MolecularBandModel()
    return _BAND


def integrate_path(profile: atm.Profile, hydro: Hydrometeors, geom: atm.PathGeometry,
                   grid: SpectralGrid, *, E_sun_nu: np.ndarray | None = None,
                   cos_theta_scatter: float | None = None) -> PathSpectra:
    """Integrate the radiative-transfer equation along ``geom`` (sensor at node 0).

    ``E_sun_nu`` is the solar spectral irradiance at the path [W m^-2 (cm^-1)^-1] and
    ``cos_theta_scatter`` the cosine of the scattering angle; together they switch on
    the single-scatter solar path-radiance term.
    """
    bm = band_model()
    a = atm.path_amounts(profile, geom)
    tau_lt = bm.tau(a)                                          # (n_nodes, 216)
    tau_mol = interp1d(bm.nu, tau_lt, axis=1, bounds_error=False,
                       fill_value=(tau_lt[:, 0], tau_lt[:, -1]))(grid.nu)
    T_mol = np.exp(-tau_mol)

    ds = geom.ds[:, None]
    zmid = geom.z_mid
    b_ext, b_abs, b_sca = hydrometeor_extinction(hydro, zmid, grid.lam_um)
    d_ext, d_abs = b_ext * ds, b_abs * ds
    cum_ext = np.vstack([np.zeros((1, grid.nu.size)), np.cumsum(d_ext, axis=0)])
    T_aer = np.exp(-cum_ext)
    T_aer_mid = np.exp(-(cum_ext[:-1] + 0.5 * d_ext))

    B = planck_nu(grid.nu, a.T_mid)                              # (n_layers, n_nu)
    mol_emit = T_mol[:-1] - T_mol[1:]
    T_mol_mid = 0.5 * (T_mol[:-1] + T_mol[1:])
    aer_emit = -np.expm1(-d_abs)
    dL = B * (mol_emit * T_aer_mid + T_mol_mid * aer_emit * T_aer[:-1])

    dLs = np.zeros_like(dL)
    if E_sun_nu is not None and cos_theta_scatter is not None and hydro.solar_path_scatter:
        g = hydro.hg_asymmetry
        phase = (1 - g * g) / (4 * np.pi * (1 + g * g - 2 * g * cos_theta_scatter) ** 1.5)
        dLs = (b_sca * ds) * phase * E_sun_nu[None, :] * T_mol_mid * T_aer_mid
        dL = dL + dLs

    zero = np.zeros((1, grid.nu.size))
    return PathSpectra(geom.s_km, geom.z_km, T_mol * T_aer, T_mol,
                       np.vstack([zero, np.cumsum(dL, axis=0)]),
                       np.vstack([zero, np.cumsum(dLs, axis=0)]))


def sky_radiance(profile: atm.Profile, hydro: Hydrometeors, grid: SpectralGrid, elevation_deg: float,
                 *, h0_km: float = 0.0, top_km: float = 50.0) -> np.ndarray:
    """Downwelling radiance [W m^-2 sr^-1 (cm^-1)^-1] seen from height ``h0_km`` looking up."""
    elevation_deg = max(float(elevation_deg), 1.0)
    L = atm.range_to_height(h0_km, -elevation_deg, top_km)
    geom = atm.make_path(h0_km, -elevation_deg, L, max_ds_km=2.0, max_dz_km=0.1)
    return integrate_path(profile, hydro, geom, grid).L_path[-1]


def slant_transmittance_to_space(profile: atm.Profile, hydro: Hydrometeors, grid: SpectralGrid,
                                 elevation_deg: float, h0_km: float = 0.0) -> np.ndarray:
    elevation_deg = max(float(elevation_deg), 1.0)
    L = atm.range_to_height(h0_km, -elevation_deg, 50.0)
    geom = atm.make_path(h0_km, -elevation_deg, L, max_ds_km=2.0, max_dz_km=0.1)
    return integrate_path(profile, hydro, geom, grid).tau_total[-1]


# --------------------------------------------------------------------------- turbulence
def cn2_profile(z_km: np.ndarray, cn2_surface: float, *, boundary_layer_km: float = 1.5,
                night: bool = False) -> np.ndarray:
    """Cn^2 [m^-2/3]: surface-layer power law (h^-4/3 day, h^-2/3 night) + HV-5/7-like aloft."""
    h = np.maximum(np.asarray(z_km) * 1000.0, 2.0)           # m, reference height 2 m
    expo = -2.0 / 3.0 if night else -4.0 / 3.0
    surf = cn2_surface * (h / 2.0) ** expo * np.exp(-h / (boundary_layer_km * 1000.0))
    hv = (0.00594 * (21.0 / 27.0) ** 2 * (1e-5 * h) ** 10 * np.exp(-h / 1000.0)
          + 2.7e-16 * np.exp(-h / 1500.0) + 1.7e-14 * np.exp(-h / 100.0) * 0.0)
    return surf + hv


def turbulence_path_integral(geom: atm.PathGeometry, cn2_surface: float, night: bool = False,
                             bl_km: float = 1.5, upto_km: float | None = None) -> float:
    """Weighted path integral of Cn^2, int Cn2(s) (1 - s/R)^(5/3) ds [m^(1/3)], for the first
    ``upto_km`` of the path (spherical wave; turbulence near the *receiver* aperture dominates).

    Returns 0 when the path is too short to integrate.  Independent of wavelength, so it can be
    computed once per path and turned into r0 for any wavelength with :func:`fried_from_integral`.
    """
    s = geom.s_km
    R = s[-1] if upto_km is None else upto_km
    m = s <= R + 1e-12
    s = s[m]
    if s.size < 2:
        return 0.0
    zmid = 0.5 * (geom.z_km[m][1:] + geom.z_km[m][:-1])
    smid = 0.5 * (s[1:] + s[:-1])
    cn2 = cn2_profile(zmid, cn2_surface, boundary_layer_km=bl_km, night=night)
    w = np.maximum(1.0 - smid / R, 0.0) ** (5.0 / 3.0)
    return float(np.sum(cn2 * w * np.diff(s) * 1000.0))          # m^(1/3)


def fried_from_integral(integral: float, wavelength_um: float) -> float:
    """Spherical-wave Fried parameter r0 = (0.423 k^2 I)^(-3/5) [m] (Fried 1966); inf for I <= 0."""
    if integral <= 0:
        return np.inf
    k = 2.0 * np.pi / (wavelength_um * 1e-6)
    return float((0.423 * k * k * integral) ** (-3.0 / 5.0))


def fried_parameter(geom: atm.PathGeometry, wavelength_um: float, cn2_surface: float,
                    night: bool = False, bl_km: float = 1.5, upto_km: float | None = None) -> float:
    """Spherical-wave Fried parameter r0 [m] for the first ``upto_km`` of the path.

    Weighting (1 - s/R)^(5/3): turbulence near the *receiver* aperture dominates.
    """
    return fried_from_integral(turbulence_path_integral(geom, cn2_surface, night, bl_km, upto_km), wavelength_um)
