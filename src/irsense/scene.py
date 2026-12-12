"""Ground scene: spectral materials, solar geometry, surface energy balance (SEB),
target thermal model and spectral surface-leaving radiance.

All spectral emissivity tables below are *representative* literature-range values
(2-14 um) intended for trade studies.  Replace or extend them with measured
ECOSTRESS / ASTER / USGS spectra via ``materials:`` in the YAML config (CSV of
``wavelength_um, emissivity``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.linalg import solve_banded

from . import atmosphere as atm
from .radiometry import SIGMA, SpectralGrid, planck_nu

#: Wavelengths [um] of the thermal-infrared emissivity points (3-14 um).
LAM_TAB_TIR = np.array([3.0, 3.5, 4.0, 4.5, 5.0, 6.0, 7.0, 8.0, 8.5, 9.0, 9.5, 10.0, 11.0, 12.0, 13.0, 14.0])
#: Wavelengths [um] of the reflectance points in the shortwave (0.9-2.5 um).
LAM_TAB_SWIR = np.array([0.9, 1.0, 1.1, 1.25, 1.4, 1.6, 1.8, 1.95, 2.2, 2.5])
LAM_TAB = np.concatenate([LAM_TAB_SWIR, LAM_TAB_TIR])


@dataclass
class Material:
    name: str
    eps_tab: np.ndarray                 # emissivity at LAM_TAB (or at lam_tab if given)
    albedo: float                       # broadband solar albedo
    k: float                            # thermal conductivity [W m^-1 K^-1]
    rho_c: float                        # volumetric heat capacity [J m^-3 K^-1]
    beta: float                         # moisture availability 0..1 (evaporation efficiency)
    z0: float                           # roughness length [m]
    specular: float = 0.0               # fraction of reflection that is specular
    lam_tab: np.ndarray = field(default_factory=lambda: LAM_TAB.copy())

    def emissivity(self, lam_um: np.ndarray) -> np.ndarray:
        return np.interp(lam_um, self.lam_tab, self.eps_tab)

    def eps_broadband(self) -> float:
        m = (self.lam_tab >= 7) & (self.lam_tab <= 14)
        return float(np.mean(self.eps_tab[m]))


def _m(name, rho_swir, eps_tir, albedo, k, rho_c_mj, beta, z0, specular=0.0):
    """Built-in material: shortwave *reflectance* at LAM_TAB_SWIR (emissivity = 1 - reflectance, Kirchhoff,
    opaque surface) followed by thermal-infrared emissivity at LAM_TAB_TIR. See docs/MATERIALS.md: the values are
    constructed from the published spectral shapes, they are not copies of measured spectra."""
    eps = np.concatenate([1.0 - np.array(rho_swir, float), np.array(eps_tir, float)])
    return Material(name, eps, albedo, k, rho_c_mj * 1e6, beta, z0, specular)


MATERIALS: dict[str, Material] = {m.name: m for m in [
    _m("grass",      [.45, .48, .48, .47, .28, .32, .27, .10, .17, .08],
       [.92, .95, .96, .96, .96, .97, .97, .97, .97, .975, .98, .98, .985, .985, .985, .985], 0.23, 0.5, 2.0, 0.40, 0.03),
    _m("dry_soil",   [.32, .36, .39, .42, .40, .44, .45, .38, .41, .39],
       [.85, .88, .90, .91, .92, .93, .93, .92, .90, .89, .91, .94, .96, .96, .96, .96], 0.28, 0.3, 1.2, 0.02, 0.005),
    _m("wet_soil",   [.14, .16, .18, .20, .12, .17, .19, .07, .13, .12],
       [.93, .95, .96, .96, .96, .97, .97, .97, .96, .96, .97, .97, .98, .98, .98, .98], 0.12, 1.5, 2.8, 0.70, 0.005),
    _m("sand",       [.45, .50, .54, .57, .58, .60, .61, .57, .59, .57],
       [.82, .86, .88, .89, .90, .90, .88, .84, .80, .82, .88, .93, .95, .95, .95, .95], 0.35, 0.25, 1.3, 0.01, 0.001),
    _m("concrete",   [.30, .32, .33, .34, .34, .35, .35, .32, .31, .31],
       [.82, .86, .88, .89, .90, .90, .89, .88, .88, .89, .92, .94, .95, .95, .95, .95], 0.30, 1.4, 2.0, 0.00, 0.002),
    _m("asphalt",    [.09, .09, .10, .10, .10, .11, .12, .11, .11, .11],
       [.93, .94, .95, .95, .95, .95, .95, .95, .95, .95, .96, .96, .97, .97, .97, .97], 0.10, 0.75, 1.9, 0.00, 0.002),
    _m("water",      [.015, .010, .008, .005, .003, .002, .002, .002, .002, .002],
       [.99, .99, .985, .98, .975, .97, .97, .97, .97, .98, .985, .985, .99, .99, .99, .99], 0.06, 100.0, 4.18, 1.00, 0.0002, 0.9),
    _m("vehicle_paint", [.30, .32, .32, .32, .30, .31, .31, .28, .28, .27],
       [.85, .88, .90, .91, .92, .92, .92, .92, .92, .93, .94, .94, .94, .94, .94, .94], 0.25, 0.3, 1.0, 0.0, 0.001, 0.05),
    _m("bare_metal", [.65, .70, .74, .78, .81, .84, .86, .87, .88, .88],
       [.12, .13, .14, .15, .16, .17, .18, .20, .21, .22, .22, .23, .24, .25, .26, .26], 0.55, 40.0, 3.0, 0.0, 0.001, 0.7),
    # Snow: no melt or latent-heat treatment, so the model can put the surface above 273.15 K (not physical).
    _m("snow",       [.90, .85, .78, .62, .30, .15, .08, .03, .05, .03],
       [.98, .985, .985, .985, .985, .985, .985, .985, .985, .985, .99, .99, .99, .99, .99, .99], 0.80, 0.25, 0.6, 0.0, 0.0005),
]}


def load_material_csv(path: str, name: str, **props) -> Material:
    arr = np.loadtxt(path, delimiter=",", comments="#", ndmin=2)
    base = dict(albedo=0.25, k=0.5, rho_c=1.5e6, beta=0.0, z0=0.005, specular=0.0)
    base.update(props)
    return Material(name, arr[:, 1], lam_tab=arr[:, 0], **base)


# --------------------------------------------------------------------------- solar / forcing
def sun_position(lat_deg: float, doy: float, hour: float) -> tuple[float, float]:
    """Solar elevation and azimuth (deg, from north, clockwise) for local solar time ``hour``."""
    dec = np.radians(23.45 * np.sin(np.radians(360.0 / 365.0 * (284 + doy))))
    h = np.radians(15.0 * (hour - 12.0))
    lat = np.radians(lat_deg)
    sin_e = np.sin(lat) * np.sin(dec) + np.cos(lat) * np.cos(dec) * np.cos(h)
    e = np.arcsin(np.clip(sin_e, -1, 1))
    cos_az = (np.sin(dec) - sin_e * np.sin(lat)) / (np.cos(e) * np.cos(lat) + 1e-12)
    az = np.degrees(np.arccos(np.clip(cos_az, -1, 1)))
    if np.sin(h) > 0:
        az = 360.0 - az
    return float(np.degrees(e)), float(az)


def cloud_solar_factor(cover: float) -> float:
    """Kasten & Czeplak (1980): global irradiance multiplier for cloud fraction (0..1)."""
    return 1.0 - 0.75 * cover ** 3.4


@dataclass
class Weather:
    """Surface weather driving both the SEB and the atmospheric profile."""
    air_temp_c: float = 20.0           # daily-mean 2 m air temperature
    air_temp_swing_k: float = 10.0     # peak-to-peak diurnal range (max near 15:00 local)
    rh_pct: float = 50.0               # RH at the mean temperature (vapour pressure held constant)
    pressure_hpa: float | None = None
    wind_ms: float = 3.0
    cloud_cover: float = 0.0           # 0..1
    cloud_base_km: float = 2.0
    wet_surface: bool = False          # rain-wetted surfaces (raises moisture availability)

    def air_temp_k(self, hour: float) -> float:
        return self.air_temp_c + 273.15 + 0.5 * self.air_temp_swing_k * np.sin(2 * np.pi * (hour - 9.0) / 24.0)

    def vapor_pressure_hpa(self) -> float:
        tm = self.air_temp_c + 273.15
        return float(self.rh_pct / 100.0 * atm.sat_vapor_pressure_hpa(tm))

    def rh_at(self, hour: float) -> float:
        return float(min(self.vapor_pressure_hpa() / atm.sat_vapor_pressure_hpa(self.air_temp_k(hour)), 1.0))


def ghi_clear(sin_elev: float) -> float:
    """Haurwitz (1945) clear-sky global horizontal irradiance [W m^-2]."""
    if sin_elev <= 0.01:
        return 0.0
    return 1098.0 * sin_elev * np.exp(-0.059 / sin_elev)


def lw_down(T_air: float, e_hpa: float, cloud: float) -> float:
    """Downwelling longwave: Brutsaert clear-sky emissivity with Maykut-Church cloud correction."""
    eps_clr = 1.24 * (max(e_hpa, 0.1) / T_air) ** (1.0 / 7.0)
    eps = min(eps_clr * (1.0 + 0.22 * cloud ** 2.75), 1.0)
    return eps * SIGMA * T_air ** 4


def _qsat(T, p_hpa):
    e = atm.sat_vapor_pressure_hpa(T)
    return 0.622 * e / (p_hpa - 0.378 * e)


def _conv_h(T_s, T_a, wind, z0, p_hpa):
    """Sensible-heat transfer coefficient [W m^-2 K^-1]: forced (log law) blended with free convection."""
    rho = p_hpa * 100.0 / (287.05 * T_a)
    u = max(wind, 0.3)
    zref = 2.0
    hf = rho * 1005.0 * 0.4 ** 2 * u / np.log(zref / max(z0, 1e-4)) ** 2
    hfree = 1.52 * abs(T_s - T_a) ** (1.0 / 3.0)
    return (hf ** 3 + hfree ** 3) ** (1.0 / 3.0)


def _surface_fluxes(T0, mat_albedo, eps, beta, z0, S, Ld, Ta, qa, wind, p_hpa):
    h = _conv_h(T0, Ta, wind, z0, p_hpa)
    LE = beta * 2.5e6 * (h / 1005.0) * (_qsat(T0, p_hpa) - qa)
    return (1 - mat_albedo) * S + eps * Ld - eps * SIGMA * T0 ** 4 - h * (T0 - Ta) - LE


@dataclass
class Diurnal:
    hours: np.ndarray
    T_surf: np.ndarray
    T_air: np.ndarray
    S: np.ndarray
    Ld: np.ndarray

    def T_at(self, hour: float) -> float:
        h = hour % 24.0
        return float(np.interp(h, self.hours, self.T_surf, period=24.0))


def _forcing(weather: Weather, lat: float, doy: float, hours, p_hpa):
    cf = cloud_solar_factor(weather.cloud_cover)
    e = weather.vapor_pressure_hpa()
    S = np.empty(len(hours)); Ld = np.empty(len(hours)); Ta = np.empty(len(hours)); qa = np.empty(len(hours))
    for i, hr in enumerate(hours):
        el, _ = sun_position(lat, doy, hr)
        S[i] = ghi_clear(np.sin(np.radians(el))) * cf
        Ta[i] = weather.air_temp_k(hr)
        Ld[i] = lw_down(Ta[i], e, weather.cloud_cover)
        qa[i] = 0.622 * e / (p_hpa - 0.378 * e)
    return S, Ld, Ta, qa


def _scalar_flux(albedo: float, eps: float, beta: float, z0: float, wind: float, p_hpa: float):
    """Scalar (``math``) version of :func:`_surface_fluxes` for the time-stepping loops.

    Same equations as ``_surface_fluxes``/``_conv_h``/``_qsat``; returns ``flux(T0, S, Ld, Ta, qa)``.
    """
    u = max(wind, 0.3)
    log_term = math.log(2.0 / max(z0, 1e-4)) ** 2
    third = 1.0 / 3.0

    def flux(T0, S, Ld, Ta, qa):
        rho = p_hpa * 100.0 / (287.05 * Ta)
        hf = rho * 1005.0 * 0.4 ** 2 * u / log_term
        hfree = 1.52 * abs(T0 - Ta) ** third
        h = (hf ** 3 + hfree ** 3) ** third
        tc = T0 - 273.15
        e = 6.1094 * math.exp(17.625 * tc / (tc + 243.04))
        LE = beta * 2.5e6 * (h / 1005.0) * (0.622 * e / (p_hpa - 0.378 * e) - qa)
        return (1 - albedo) * S + eps * Ld - eps * SIGMA * T0 ** 4 - h * (T0 - Ta) - LE

    return flux


def diurnal_surface_temperature(mat: Material, weather: Weather, lat_deg: float, doy: float,
                                p_hpa: float = 1013.25, days: int = 8, dt: float = 240.0) -> Diurnal:
    """1-D heat conduction to a depth of ~1 m, forced by the full surface energy balance
    (net shortwave + longwave, sensible, latent, ground flux); backward-Euler with a
    Newton-linearised surface node, spun up to a periodic diurnal cycle.

    Each backward-Euler step solves (A0 - F' e0 e0^T) T = b, where the tridiagonal conduction
    matrix A0 is fixed and only the surface node carries the Newton slope F'.  A0 is inverted
    once; each solve is then one mat-vec plus a Sherman-Morrison rank-1 correction
    (Golub & Van Loan, *Matrix Computations*, 4th ed., sec. 2.1.4), which gives the same
    solution as a banded LU solve to round-off.
    """
    n = 27     # nodes to ~2.6 m depth (deep enough for diurnal + water mixed-layer storage)
    z = np.concatenate([[0.0], 0.002 * (1.25 ** np.arange(1, n) - 1) / 0.25])
    Kc = mat.k / np.diff(z)                                           # conductance between nodes
    cell = np.empty(n)
    cell[0] = z[1] / 2; cell[-1] = (z[-1] - z[-2]) / 2; cell[1:-1] = (z[2:] - z[:-2]) / 2
    C = mat.rho_c * cell
    eps = mat.eps_broadband()
    beta = max(mat.beta, 0.8) if weather.wet_surface else mat.beta
    steps_day = int(round(86400 / dt))
    hrs = np.arange(steps_day) * dt / 3600.0
    S, Ld, Ta, qa = _forcing(weather, lat_deg, doy, hrs, p_hpa)
    S, Ld, Ta, qa = (x.tolist() for x in (S, Ld, Ta, qa))
    A0 = np.diag(C / dt)
    A0[np.arange(n - 1), np.arange(n - 1)] += Kc
    A0[np.arange(1, n), np.arange(1, n)] += Kc
    A0[np.arange(n - 1), np.arange(1, n)] = -Kc
    A0[np.arange(1, n), np.arange(n - 1)] = -Kc
    Ainv = np.linalg.inv(A0)
    zcol = Ainv[:, 0].copy()                                          # A0^-1 e0
    z0 = float(zcol[0])
    Cdt = C / dt
    flux = _scalar_flux(mat.albedo, eps, beta, mat.z0, weather.wind_ms, p_hpa)
    T = np.full(n, weather.air_temp_c + 273.15)
    out = np.zeros(steps_day)
    for day in range(days):
        last = day == days - 1
        for i in range(steps_day):
            Si, Ldi, Tai, qai = S[i], Ld[i], Ta[i], qa[i]
            base = Ainv @ (Cdt * T)                                   # A0^-1 (C/dt T_old)
            base0 = float(base[0])
            T0s = float(T[0])
            for _ in range(4):
                F = flux(T0s, Si, Ldi, Tai, qai)
                Fp = (flux(T0s + 0.05, Si, Ldi, Tai, qai) - F) / 0.05
                r = F - Fp * T0s                                      # surface-node rhs increment
                y0 = base0 + z0 * r
                Tn0 = y0 / (1.0 - Fp * z0)
                if abs(Tn0 - T0s) < 1e-3:
                    T0s = Tn0; break
                T0s = Tn0
            y = base + zcol * r
            T = y + zcol * (Fp * y0 / (1.0 - Fp * z0))
            if last:
                out[i] = T[0]
    return Diurnal(hrs, out, np.asarray(Ta), np.asarray(S), np.asarray(Ld))


def _diurnal_surface_temperature_reference(mat: Material, weather: Weather, lat_deg: float, doy: float,
                                p_hpa: float = 1013.25, days: int = 8, dt: float = 240.0) -> Diurnal:
    """Original banded-LU implementation of :func:`diurnal_surface_temperature`.

    Kept only so tests can check the fast solver against it; do not call it in new code."""
    n = 27     # nodes to ~2.6 m depth (deep enough for diurnal + water mixed-layer storage)
    z = np.concatenate([[0.0], 0.002 * (1.25 ** np.arange(1, n) - 1) / 0.25])
    Kc = mat.k / np.diff(z)                                           # conductance between nodes
    cell = np.empty(n)
    cell[0] = z[1] / 2; cell[-1] = (z[-1] - z[-2]) / 2; cell[1:-1] = (z[2:] - z[:-2]) / 2
    C = mat.rho_c * cell
    eps = mat.eps_broadband()
    beta = max(mat.beta, 0.8) if weather.wet_surface else mat.beta
    steps_day = int(round(86400 / dt))
    hrs = np.arange(steps_day) * dt / 3600.0
    S, Ld, Ta, qa = _forcing(weather, lat_deg, doy, hrs, p_hpa)
    T = np.full(n, weather.air_temp_c + 273.15)
    out = np.zeros(steps_day)
    for day in range(days):
        for i in range(steps_day):
            T0s = T[0]; Told = T.copy()
            for _ in range(4):
                F = _surface_fluxes(T0s, mat.albedo, eps, beta, mat.z0, S[i], Ld[i], Ta[i], qa[i], weather.wind_ms, p_hpa)
                Fp = (_surface_fluxes(T0s + 0.05, mat.albedo, eps, beta, mat.z0, S[i], Ld[i], Ta[i], qa[i], weather.wind_ms, p_hpa) - F) / 0.05
                ab = np.zeros((3, n))
                ab[1] = C / dt
                ab[1, :-1] += Kc; ab[1, 1:] += Kc
                ab[0, 1:] = -Kc; ab[2, :-1] = -Kc
                ab[1, 0] += -Fp
                rhs = C / dt * Told
                rhs[0] += F - Fp * T0s
                Tn = solve_banded((1, 1), ab, rhs)
                if abs(Tn[0] - T0s) < 1e-3:
                    T0s = Tn[0]; break
                T0s = Tn[0]
            T = Tn
            if day == days - 1:
                out[i] = T[0]
    return Diurnal(hrs, out, Ta, S, Ld)


@dataclass
class TargetThermal:
    """Thin-skin lumped-capacitance target (flat top surface exposed to sun/sky/air)."""
    skin_c_per_area: float = 1.2e4      # rho*c*thickness [J m^-2 K^-1] (~3 mm steel)
    internal_w_m2: float = 0.0          # waste heat conducted into the skin [W m^-2]


def diurnal_target_temperature(mat: Material, tt: TargetThermal, weather: Weather, lat_deg: float,
                               doy: float, p_hpa: float = 1013.25, days: int = 4, dt: float = 120.0) -> Diurnal:
    steps_day = int(round(86400 / dt))
    hrs = np.arange(steps_day) * dt / 3600.0
    S, Ld, Ta, qa = _forcing(weather, lat_deg, doy, hrs, p_hpa)
    Sl, Ldl, Tal, qal = (x.tolist() for x in (S, Ld, Ta, qa))
    eps = mat.eps_broadband()
    flux = _scalar_flux(mat.albedo, eps, 0.0, mat.z0, weather.wind_ms, p_hpa)
    q_int = tt.internal_w_m2
    c_dt = tt.skin_c_per_area / dt
    T = weather.air_temp_c + 273.15
    out = np.zeros(steps_day)
    for day in range(days):
        for i in range(steps_day):
            Si, Ldi, Tai, qai = Sl[i], Ldl[i], Tal[i], qal[i]
            T0 = T
            for _ in range(5):
                F = flux(T0, Si, Ldi, Tai, qai) + q_int
                Fp = (flux(T0 + 0.05, Si, Ldi, Tai, qai) + q_int - F) / 0.05
                Tn = (c_dt * T + F - Fp * T0) / (c_dt - Fp)
                if abs(Tn - T0) < 1e-3:
                    T0 = Tn; break
                T0 = Tn
            T = T0
            if day == days - 1:
                out[i] = T
    return Diurnal(hrs, out, Ta, S, Ld)


# --------------------------------------------------------------------------- spectral radiance
@dataclass
class Illumination:
    """Spectral illumination at the ground (all on the work grid)."""
    sun_elev_deg: float
    sun_az_deg: float
    E_sun_horiz: np.ndarray        # direct solar irradiance on a horizontal surface [W m^-2 (cm^-1)^-1]
    E_sky: np.ndarray              # hemispherical sky irradiance [W m^-2 (cm^-1)^-1]
    L_sky_mirror: np.ndarray       # sky radiance in the specular direction [W m^-2 sr^-1 (cm^-1)^-1]


def surface_leaving_radiance(grid: SpectralGrid, mat: Material, T_s: float, ill: Illumination,
                             view_depression_deg: float) -> np.ndarray:
    """L = eps B(T) + diffuse reflection (sky+sun) + specular reflection of the sky."""
    eps = mat.emissivity(grid.lam_um)
    rho = 1.0 - eps
    L = eps * planck_nu(grid.nu, T_s)
    fs = mat.specular
    L = L + (1 - fs) * rho * (ill.E_sky + ill.E_sun_horiz) / np.pi
    if fs > 0:
        cos_i = np.sin(np.radians(max(view_depression_deg, 1.0)))   # incidence angle from surface normal
        rho_s = rho + (1 - rho) * (1 - cos_i) ** 5                  # Schlick grazing-angle boost
        L = L + fs * rho_s * ill.L_sky_mirror
    return L
