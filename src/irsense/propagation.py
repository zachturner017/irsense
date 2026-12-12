"""Path radiative transfer: molecular band model x Rayleigh/aerosol/fog/rain/cloud extinction,
thermal path radiance, optional single-scatter solar path radiance, sky radiance,
and optical-turbulence (Fried parameter) integrals.

Scattering (Phase 5).  Molecular (Rayleigh) scattering uses the Hansen & Travis (1974) optical depth and
the Rayleigh phase function p(t) = 3/(16 pi) (1 + cos^2 t) [sr^-1]; aerosol, fog, rain and cloud use a
Henyey-Greenstein phase function (Henyey & Greenstein 1941) with one asymmetry parameter.  Solar
scattering is *single scattering only* (no second and higher orders and no ground-atmosphere
interreflection); the solar beam is attenuated to the scattering height, not to the ground.  The size of
what that leaves out is discussed in docs/THEORY.md and flagged by ``validity.py``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.interpolate import interp1d

from functools import lru_cache

from . import atmosphere as atm
from .radiometry import SpectralGrid, planck_nu

M_AIR_KG = 4.8097e-26           # mean mass of a dry-air molecule (28.964 u)
N_STP_M3 = 2.6868e25            # Loschmidt number: molecules per m^3 at 273.15 K, 1013.25 hPa
#: Vertical column of the standard atmosphere in km of air at STP density: p0 / (g m N_stp) = 7.99 km.
RAYLEIGH_COLUMN_KM = atm.P_STP * 100.0 / (atm.G0 * M_AIR_KG * N_STP_M3) / 1000.0


def rayleigh_tau_sea_level(lam_um):
    """Rayleigh optical depth of the whole atmosphere at 1013.25 hPa, Hansen & Travis (1974):

        tau_R = 0.008569 lam^-4 (1 + 0.0113 lam^-2 + 0.00013 lam^-4)      (lam in um)

    as tabulated by Teillet (1990, Appl. Opt. 29, 1897). It gives 0.0973 at 0.55 um and agrees with
    Bodhaine et al. (1999, J. Atmos. Oceanic Technol. 16, 1854, eq. 30) to under 1 % over 0.55-1.7 um.
    """
    lam = np.asarray(lam_um, dtype=float)
    return 0.008569 * lam ** -4 * (1.0 + 0.0113 * lam ** -2 + 0.00013 * lam ** -4)


def rayleigh_phase(cos_t):
    """Rayleigh phase function [sr^-1]; integrates to 1 over the sphere (isotropic particles, no depolarisation term)."""
    return 3.0 / (16.0 * np.pi) * (1.0 + np.asarray(cos_t) ** 2)


def hg_phase(cos_t, g):
    """Henyey-Greenstein phase function [sr^-1]; integrates to 1 over the sphere."""
    return (1 - g * g) / (4 * np.pi * (1 + g * g - 2 * g * np.asarray(cos_t)) ** 1.5)


def rayleigh_phase_azmean(view_el_deg: float, sun_el_deg: float) -> float:
    """Rayleigh phase averaged over azimuth, for a view and a sun elevation.

    cos t = a + b cos(phi) with a = sin(e_v) sin(e_s), b = cos(e_v) cos(e_s); the azimuth mean of cos^2 t is a^2 + b^2/2.
    """
    ev, es = np.radians(view_el_deg), np.radians(sun_el_deg)
    a, b = np.sin(ev) * np.sin(es), np.cos(ev) * np.cos(es)
    return float(3.0 / (16.0 * np.pi) * (1.0 + a * a + 0.5 * b * b))


def hg_phase_azmean(view_el_deg: float, sun_el_deg: float, g: float, n_phi: int = 128) -> float:
    ev, es = np.radians(view_el_deg), np.radians(sun_el_deg)
    phi = (np.arange(n_phi) + 0.5) * 2.0 * np.pi / n_phi
    return float(np.mean(hg_phase(np.sin(ev) * np.sin(es) + np.cos(ev) * np.cos(es) * np.cos(phi), g)))


@lru_cache(maxsize=64)
def hg_fraction_down(sun_el_deg: float, g: float) -> float:
    """Fraction of singly scattered power that goes into the downward hemisphere for a beam from the sun
    (Henyey-Greenstein; Rayleigh is exactly 1/2 for every sun elevation)."""
    es = np.radians(sun_el_deg)
    n_a, n_p = 360, 180
    al = (np.arange(n_a) + 0.5) * (0.5 * np.pi / n_a)               # polar angle from the nadir
    phi = (np.arange(n_p) + 0.5) * (2.0 * np.pi / n_p)
    A, P = np.meshgrid(al, phi, indexing="ij")
    cos_t = np.cos(es) * np.sin(A) * np.cos(P) + np.sin(es) * np.cos(A)
    return float(np.sum(hg_phase(cos_t, g) * np.sin(A)) * (0.5 * np.pi / n_a) * (2.0 * np.pi / n_p))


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


def _e_at_heights(E_sun_z, z_mid: np.ndarray) -> np.ndarray:
    """Solar beam irradiance at layer heights, linear in height: (n_layers, n_nu)."""
    zg, E = E_sun_z
    z = np.clip(z_mid, zg[0], zg[-1])
    j = np.clip(np.searchsorted(zg, z, side="right") - 1, 0, zg.size - 2)
    w = ((z - zg[j]) / (zg[j + 1] - zg[j]))[:, None]
    return E[j] * (1.0 - w) + E[j + 1] * w


def integrate_path(profile: atm.Profile, hydro: Hydrometeors, geom: atm.PathGeometry,
                   grid: SpectralGrid, *, E_sun_nu: np.ndarray | None = None,
                   cos_theta_scatter: float | None = None, E_sun_z=None,
                   phases: tuple[float, float] | None = None) -> PathSpectra:
    """Integrate the radiative-transfer equation along ``geom`` (sensor at node 0).

    The single-scatter solar path-radiance term is switched on by the solar irradiance (``E_sun_nu``,
    one spectrum for the whole path, or ``E_sun_z`` = (heights, E[height, nu]) attenuated to each
    scattering height) together with the scattering geometry: ``cos_theta_scatter`` (cosine of the
    scattering angle) or ``phases`` = (Rayleigh, Henyey-Greenstein) phase values already averaged over
    azimuth (used for the sky). Rayleigh scattering also attenuates the path in every band.
    """
    bm = band_model()
    a = atm.path_amounts(profile, geom)
    tau_lt = bm.tau(a)                                          # (n_nodes, n_bins)
    tau_mol = interp1d(bm.nu, tau_lt, axis=1, bounds_error=False,
                       fill_value=(tau_lt[:, 0], tau_lt[:, -1]))(grid.nu)
    T_mol = np.exp(-tau_mol)

    ds = geom.ds[:, None]
    zmid = geom.z_mid
    b_ext, b_abs, b_sca = hydrometeor_extinction(hydro, zmid, grid.lam_um)
    p_air, T_air, _, _ = profile.at(zmid)
    rho_rel = (p_air / atm.P_STP) * (atm.T_STP / T_air)
    b_ray = (rayleigh_tau_sea_level(grid.lam_um) / RAYLEIGH_COLUMN_KM)[None, :] * rho_rel[:, None]
    b_ext = b_ext + b_ray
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
    sun = E_sun_nu is not None or E_sun_z is not None
    if sun and hydro.solar_path_scatter and (cos_theta_scatter is not None or phases is not None):
        if phases is not None:
            p_r, p_h = phases
        else:
            p_r, p_h = float(rayleigh_phase(cos_theta_scatter)), float(hg_phase(cos_theta_scatter, hydro.hg_asymmetry))
        E = _e_at_heights(E_sun_z, zmid) if E_sun_z is not None else E_sun_nu[None, :]
        dLs = ds * (b_ray * p_r + b_sca * p_h) * E * T_mol_mid * T_aer_mid
        dL = dL + dLs

    zero = np.zeros((1, grid.nu.size))
    return PathSpectra(geom.s_km, geom.z_km, T_mol * T_aer, T_mol,
                       np.vstack([zero, np.cumsum(dL, axis=0)]),
                       np.vstack([zero, np.cumsum(dLs, axis=0)]))


def path_transmittance(profile: atm.Profile, hydro: Hydrometeors, geom: atm.PathGeometry, grid: SpectralGrid) -> np.ndarray:
    """Transmittance from the sensor to every node, (n_nodes, n_nu): :func:`integrate_path` without emission
    or scattering (about half the cost), for the solar beam and the diffuse source."""
    bm = band_model()
    a = atm.path_amounts(profile, geom)
    tau_lt = bm.tau(a)
    tau_mol = interp1d(bm.nu, tau_lt, axis=1, bounds_error=False, fill_value=(tau_lt[:, 0], tau_lt[:, -1]))(grid.nu)
    zmid = geom.z_mid
    b_ext, _, _ = hydrometeor_extinction(hydro, zmid, grid.lam_um)
    p_air, T_air, _, _ = profile.at(zmid)
    b_ray = (rayleigh_tau_sea_level(grid.lam_um) / RAYLEIGH_COLUMN_KM)[None, :] * ((p_air / atm.P_STP) * (atm.T_STP / T_air))[:, None]
    tau_ext = np.vstack([np.zeros((1, grid.nu.size)), np.cumsum((b_ext + b_ray) * geom.ds[:, None], axis=0)])
    return np.exp(-tau_mol - tau_ext)


#: Heights [km] at which the solar beam and the diffuse source are tabulated.
SOLAR_Z_KM = np.concatenate([np.arange(0.0, 1.0, 0.05), np.arange(1.0, 10.0, 0.25), np.arange(10.0, 50.01, 1.0)])


def solar_beam_profile(profile: atm.Profile, hydro: Hydrometeors, grid: SpectralGrid, sun_el_deg: float,
                       E0_nu: np.ndarray, z_km: np.ndarray = SOLAR_Z_KM):
    """Direct solar irradiance on a surface normal to the beam, at each height in ``z_km``.

    E(z) = E0 T(z -> top), with T(z -> top) = T(ground -> top) / T(ground -> z) along the slant path
    to the sun. Exact for Rayleigh and aerosol (multiplicative); for the band-model molecular part it is
    the ratio of two Curtis-Godson transmittances, which is a first-order approximation.
    """
    el = max(float(sun_el_deg), 1.0)
    geom = atm.make_path(0.0, -el, atm.range_to_height(0.0, -el, 50.0), max_ds_km=2.0, max_dz_km=0.1)
    T = path_transmittance(profile, hydro, geom, grid)
    z = np.minimum(z_km, geom.z_km[-1])
    Tz = interp1d(geom.z_km, T, axis=0)(z)
    ratio = np.minimum(T[-1][None, :] / np.maximum(Tz, 1e-30), 1.0)
    return z_km, E0_nu[None, :] * ratio


def sky_diffuse_solar(profile: atm.Profile, hydro: Hydrometeors, grid: SpectralGrid, sun_el_deg: float,
                      E_beam_z) -> np.ndarray:
    """Single-scatter diffuse solar irradiance on a horizontal ground surface [W m^-2 (cm^-1)^-1].

    Per horizontal area, a layer dz scatters E_n(z) b(z) dz out of the beam (E_n normal to the beam; the
    cos(zenith) of the projected area cancels the 1/cos of the slant path). The share going downward is
    1/2 for Rayleigh and :func:`hg_fraction_down` for the Henyey-Greenstein components; it reaches the
    ground attenuated by the transmittance of a diffusivity path (secant 5/3, elevation 36.87 deg).
    Ground-atmosphere interreflection and second-order scattering are not included.
    """
    zg, E = E_beam_z
    zm = 0.5 * (zg[1:] + zg[:-1])
    dz = np.diff(zg)
    _, _, b_sca = hydrometeor_extinction(hydro, zm, grid.lam_um)
    p_air, T_air, _, _ = profile.at(zm)
    b_ray = (rayleigh_tau_sea_level(grid.lam_um) / RAYLEIGH_COLUMN_KM)[None, :] * ((p_air / atm.P_STP) * (atm.T_STP / T_air))[:, None]
    f_h = hg_fraction_down(round(max(float(sun_el_deg), 1.0), 2), float(hydro.hg_asymmetry))
    En = 0.5 * (E[1:] + E[:-1])
    geom = atm.make_path(0.0, -DIFFUSIVITY_EL_DEG, atm.range_to_height(0.0, -DIFFUSIVITY_EL_DEG, 50.0),
                         max_ds_km=2.0, max_dz_km=0.1)
    Td = interp1d(geom.z_km, path_transmittance(profile, hydro, geom, grid), axis=0)(np.minimum(zm, geom.z_km[-1]))
    return np.sum(En * (0.5 * b_ray + f_h * b_sca) * dz[:, None] * Td, axis=0)


DIFFUSIVITY_EL_DEG = 36.87           # secant 5/3


def sky_radiance(profile: atm.Profile, hydro: Hydrometeors, grid: SpectralGrid, elevation_deg: float,
                 *, h0_km: float = 0.0, top_km: float = 50.0, sun: tuple | None = None) -> np.ndarray:
    """Downwelling radiance [W m^-2 sr^-1 (cm^-1)^-1] seen from height ``h0_km`` looking up.

    ``sun`` = (sun elevation [deg], E_beam_z) adds the single-scattered sunlight, averaged over azimuth
    relative to the sun (so it does not depend on where the sensor looks).
    """
    elevation_deg = max(float(elevation_deg), 1.0)
    L = atm.range_to_height(h0_km, -elevation_deg, top_km)
    geom = atm.make_path(h0_km, -elevation_deg, L, max_ds_km=2.0, max_dz_km=0.1)
    if sun is None:
        return integrate_path(profile, hydro, geom, grid).L_path[-1]
    es, Ez = sun
    ph = (rayleigh_phase_azmean(elevation_deg, es), hg_phase_azmean(elevation_deg, es, hydro.hg_asymmetry))
    return integrate_path(profile, hydro, geom, grid, E_sun_z=Ez, phases=ph).L_path[-1]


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
