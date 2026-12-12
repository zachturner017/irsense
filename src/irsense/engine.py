"""Staged, cached scenario evaluation.

The radiometric chain is split into four stages so that a control change recomputes only what
it affects (see ``docs/PLAN.md``):

1. **Thermal state** - 24 h diurnal ground and target temperatures (surface energy balance).
2. **Atmosphere + illumination** - profile, hydrometeors, sun position, sky and solar spectra.
3. **Path spectra** - transmittance, path radiance and the Cn^2 path integral, *per range*.
4. **Sensor + detection** - MTF, signal, noise, SNR, Pd, TTP, vectorised over range.

Stages 1-3 are cached in :mod:`irsense.cache` under a hash of exactly the config values they
read; stage 4 is cheap and always recomputed.  ``evaluate(cfg)`` gives the same numbers as the
original single-pass ``Scenario.evaluate`` (checked against golden files in ``tests/``).
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from scipy.stats import norm

from . import atmosphere as atm
from . import propagation as pp
from . import scene as sc
from .cache import StageCache, freeze, stable_hash
from .config import Config
from .detector import Detector
from .optics import Optics
from . import nightsky as ns
from .clutter import filtered_fraction
from .radiometry import SpectralGrid, planck_nu, dL_dT_band, earth_sun_factor, make_grid, planck_photon_nu, solar_exo_irradiance_nu
from .sensor import peak_pixel_fraction, ttp_probability

SKY_ELEV_TABLE = np.array([2.0, 5.0, 10.0, 20.0, 40.0, 90.0])
FIDELITIES = ("preview", "full")

# Stage caches.  Path entries are per range (~14 KB each); thermal entries hold two 360-720
# sample curves; atmosphere entries hold a 6 x n_nu sky table plus profiles (~200 KB).
THERMAL_BG_CACHE = StageCache("thermal_background", 64)
THERMAL_TG_CACHE = StageCache("thermal_target", 64)
ATMOS_CACHE = StageCache("atmosphere", 32)
PATH_CACHE = StageCache("path", 2048)
MATERIAL_CACHE = StageCache("custom_material", 32)
DIURNAL_CACHE = StageCache("diurnal", 64)


class Cancelled(Exception):
    """Raised inside :func:`evaluate` when the caller's ``cancel()`` returns True."""


def _check(cancel):
    if cancel is not None and cancel():
        raise Cancelled()


# ============================================================================ helpers
def default_ranges(cfg: Config) -> np.ndarray:
    r = cfg.platform.ranges
    return (np.geomspace if r.log else np.linspace)(r.start_km, r.stop_km, r.num)


def preview_ranges(ranges_km) -> np.ndarray:
    """Every second range plus the last one: the full run then reuses every preview path."""
    r = np.asarray(ranges_km, float)
    idx = np.unique(np.r_[np.arange(0, r.size, 2), r.size - 1])
    return r[idx]


def grid_bounds(cfg: Config) -> tuple[float, float]:
    """Wavenumber grid bounds [cm^-1] for the band: the band plus margins, snapped to 5 cm^-1."""
    b = cfg.band
    nu_lo, nu_hi = atm.band_model_range()          # the fitted range of the shipped band model
    m_long, m_short = (0.15, 0.15) if b.lambda_max_um <= 2.6 else (0.4, 0.3)     # tighter margins for narrow SWIR edges
    lo = max(nu_lo, 1e4 / (b.lambda_max_um + m_long))
    hi = min(nu_hi, 1e4 / (b.lambda_min_um - m_short))
    return float(np.floor(lo / 5) * 5), float(np.ceil(hi / 5) * 5)


def grid_spacing(cfg: Config) -> float:
    """Grid step [cm^-1]: 5, or 10 for grids wider than 2500 cm^-1 (the band model is on a 20 cm^-1 grid,
    so 10 cm^-1 loses nothing there; it keeps SWIR evaluations about as fast as MWIR ones)."""
    lo, hi = grid_bounds(cfg)
    return 5.0 if hi - lo <= 2500.0 else 10.0


def ground_pressure_hpa(cfg: Config) -> float:
    return cfg.atmosphere.pressure_hpa or atm.std_pressure_hpa(cfg.platform.ground_elevation_m)


def make_weather(cfg: Config) -> sc.Weather:
    a = cfg.atmosphere
    return sc.Weather(a.air_temp_c, a.air_temp_swing_k, a.rh_pct, a.pressure_hpa, a.wind_ms,
                      a.cloud_cover, a.cloud_base_m / 1000.0, a.wet_surface or a.rain_rate_mm_hr > 0)


def _file_digest(path) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return "missing"


def resolve_material(cfg: Config, name: str) -> sc.Material:
    """A material by name: custom CSV materials of this config first, then the built-in table."""
    custom = cfg.scene.materials.get(name)
    if custom is not None:
        d = dict(custom)
        csv = d.pop("csv")
        key = stable_hash({"name": name, "csv": str(csv), "digest": _file_digest(csv), "props": d})
        return MATERIAL_CACHE.get(key, lambda: sc.load_material_csv(csv, name, **d))[0]
    if name not in sc.MATERIALS:
        raise ValueError(f"unknown material {name!r}; built-in: {sorted(sc.MATERIALS)}")
    return sc.MATERIALS[name]


def effective_wavelengths(grid: SpectralGrid, det: Detector) -> tuple[np.ndarray, np.ndarray]:
    """Five equal-weight wavelengths at the quintiles of the in-band 300 K photon response."""
    lam = grid.lam_um
    w = det.S * planck_photon_nu(grid.nu, 300.0)
    order = np.argsort(lam)
    cw = np.cumsum(w[order]) / w.sum()
    qs = (np.arange(5) + 0.5) / 5
    lam_s = np.array([lam[order][np.searchsorted(cw, q)] for q in qs])
    return lam_s, np.full(5, 0.2)


def detection_threshold(cfg: Config) -> float:
    """Gaussian threshold (in sigma) for the requested per-pixel Pfa; two-sided when polarity is 'both'."""
    pfa = cfg.processing.pfa_per_pixel
    return float(norm.isf(pfa / 2.0 if cfg.processing.detect_polarity == "both" else pfa))


def effective_snr(cfg: Config, snr):
    pol = cfg.processing.detect_polarity
    return np.abs(snr) if pol == "both" else (snr if pol == "hot" else -snr)


def exp_smear_rad(cfg: Config) -> float:
    """Blur length [rad] of a thermal detector's time constant under the residual LOS rate."""
    if cfg.detector.kind != "thermal":
        return 0.0
    return cfg.optics.los_rate_urad_s * 1e-6 * cfg.detector.thermal_time_constant_ms * 1e-3


# ============================================================================ stage 1: thermal
@dataclass
class ThermalState:
    bg: sc.Material
    tg: sc.Material
    bg_diurnal: sc.Diurnal
    tg_diurnal: sc.Diurnal | None           # None unless target.temperature_mode == "thermal"
    relaxed: bool = False                   # True when a preview used a shortened spin-up

    def temperatures(self, cfg: Config, hour: float) -> tuple[float, float]:
        """(T_background, T_target) [K] at ``hour``; indexing only, no recomputation."""
        T_bg = self.bg_diurnal.T_at(hour)
        t = cfg.scene.target
        if t.temperature_mode == "delta_t":
            return T_bg, T_bg + t.delta_t_k
        if t.temperature_mode == "absolute":
            return T_bg, t.temperature_c + 273.15
        return T_bg, self.tg_diurnal.T_at(hour)


_RELAXED_DAYS = {"surface": 4, "target": 2}     # preview spin-up (full: 8 and 4 days)


def _forcing_key(cfg: Config) -> dict:
    a, s = cfg.atmosphere, cfg.site
    return dict(air_temp_c=a.air_temp_c, swing=a.air_temp_swing_k, rh=a.rh_pct, wind=a.wind_ms,
                cloud=a.cloud_cover, wet=bool(a.wet_surface or a.rain_rate_mm_hr > 0),
                lat=s.lat_deg, doy=s.day_of_year, p0=ground_pressure_hpa(cfg))


def _material_key(m: sc.Material) -> dict:
    return dict(name=m.name, eps=m.eps_tab, lam=m.lam_tab, albedo=m.albedo, k=m.k, rho_c=m.rho_c,
                beta=m.beta, z0=m.z0, specular=m.specular)


def thermal_stage(cfg: Config, fidelity: str = "full") -> tuple[ThermalState, bool]:
    """Diurnal ground and target temperatures.  Returns (state, fully_cached)."""
    bg = resolve_material(cfg, cfg.scene.background)
    tg = resolve_material(cfg, cfg.scene.target.material)
    weather, p0, site = make_weather(cfg), ground_pressure_hpa(cfg), cfg.site
    forcing = _forcing_key(cfg)
    relaxed_any = False

    def cached(cache, base_key, compute_full, compute_relaxed):
        nonlocal relaxed_any
        full_key = stable_hash({**base_key, "fidelity": "full"})
        if fidelity == "preview":
            hit = cache.peek(full_key)
            if hit is not None:
                return hit, True
            relaxed_any = True
            return cache.get(stable_hash({**base_key, "fidelity": "preview"}), compute_relaxed)
        return cache.get(full_key, compute_full)

    bkey = {"material": _material_key(bg), "forcing": forcing}
    bg_d, hit_b = cached(
        THERMAL_BG_CACHE, bkey,
        lambda: sc.diurnal_surface_temperature(bg, weather, site.lat_deg, site.day_of_year, p0),
        lambda: sc.diurnal_surface_temperature(bg, weather, site.lat_deg, site.day_of_year, p0,
                                               days=_RELAXED_DAYS["surface"]))
    tg_d, hit_t = None, True
    t = cfg.scene.target
    if t.temperature_mode == "thermal":
        tt = sc.TargetThermal(t.skin_heat_capacity_j_m2k, t.internal_heat_w_m2)
        tkey = {"material": _material_key(tg), "forcing": forcing, "skin": tt.skin_c_per_area, "q": tt.internal_w_m2}
        tg_d, hit_t = cached(
            THERMAL_TG_CACHE, tkey,
            lambda: sc.diurnal_target_temperature(tg, tt, weather, site.lat_deg, site.day_of_year, p0),
            lambda: sc.diurnal_target_temperature(tg, tt, weather, site.lat_deg, site.day_of_year, p0,
                                                  days=_RELAXED_DAYS["target"]))
    return ThermalState(bg, tg, bg_d, tg_d, relaxed_any), hit_b and hit_t


# ============================================================================ stage 2: atmosphere
@dataclass
class AtmosState:
    key: str
    grid: SpectralGrid
    weather: sc.Weather
    p0: float
    hour: float
    T_air: float
    profile: atm.Profile
    hydro: pp.Hydrometeors
    sun_el: float
    sun_az: float
    E_sky: np.ndarray
    sky_table: np.ndarray
    E_sun_norm: np.ndarray
    E_sun_horiz: np.ndarray
    E_sun_z: tuple | None = None      # (heights, beam irradiance at each height [W m^-2 (cm^-1)^-1]) when the sun is up

    def illumination(self, depression_deg: float) -> sc.Illumination:
        return sc.Illumination(self.sun_el, self.sun_az, self.E_sun_horiz, self.E_sky, self.sky_mirror(depression_deg))

    def sky_mirror(self, depression_deg):
        """Sky radiance in the specular direction, interpolated in elevation (scalar or array)."""
        x = np.atleast_1d(np.asarray(depression_deg, float))
        xp = SKY_ELEV_TABLE
        j = np.clip(np.searchsorted(xp, x, side="right") - 1, 0, xp.size - 2)
        slope = (self.sky_table[j + 1] - self.sky_table[j]) / (xp[j + 1] - xp[j])[:, None]
        out = slope * (x - xp[j])[:, None] + self.sky_table[j]
        out = np.where((x <= xp[0])[:, None], self.sky_table[0], out)
        out = np.where((x >= xp[-1])[:, None], self.sky_table[-1], out)
        return out[0] if np.ndim(depression_deg) == 0 else out


def atmos_key(cfg: Config) -> str:
    a = dict(vars(cfg.atmosphere))
    a.pop("wind_ms"); a.pop("cn2_surface")            # read only by stages 1 and 3
    return stable_hash({"atmosphere": a, "site": vars(cfg.site), "p0": ground_pressure_hpa(cfg),
                        "grid": grid_bounds(cfg), "dnu": grid_spacing(cfg)})


def _compute_atmos(cfg: Config, key: str) -> AtmosState:
    a, site = cfg.atmosphere, cfg.site
    grid = make_grid(*grid_bounds(cfg), grid_spacing(cfg))
    weather, p0, hour = make_weather(cfg), ground_pressure_hpa(cfg), site.local_hour
    T_air = weather.air_temp_k(hour)
    profile = atm.Profile.from_afgl(a.model, T0_k=T_air, rh0=weather.rh_at(hour), p0_hpa=p0,
                                    bl_height_km=a.bl_height_m / 1000.0)
    clouds = [pp.CloudLayer(c["base_m"] / 1000, c["top_m"] / 1000, c.get("ext_km1", 45.0)) for c in a.cloud_layers]
    hydro = pp.Hydrometeors(
        visibility_km=a.visibility_km, aerosol_scale_height_km=a.aerosol_scale_height_m / 1000.0,
        fog_visibility_km=a.fog_visibility_km, fog_depth_km=a.fog_depth_m / 1000.0,
        rain_rate_mm_hr=a.rain_rate_mm_hr, rain_top_km=a.rain_top_m / 1000.0, cloud_layers=clouds,
        solar_path_scatter=a.solar_path_scatter)
    el, az = sc.sun_position(site.lat_deg, site.day_of_year, hour)
    clear = pp.Hydrometeors(**{**hydro.__dict__, "cloud_layers": [], "rain_rate_mm_hr": 0.0, "fog_visibility_km": None})
    Cc = a.cloud_cover
    diffus_el = pp.DIFFUSIVITY_EL_DEG                          # secant 5/3 diffusivity
    day = el > 1.0
    kc = sc.cloud_solar_factor(Cc)
    E0 = solar_exo_irradiance_nu(grid.nu, earth_sun_factor(site.day_of_year))
    E_sun_z = sun_sky = None
    E_dif = np.zeros_like(grid.nu)
    if day:
        zg, Eb = pp.solar_beam_profile(profile, clear, grid, el, E0)
        E_dif = pp.sky_diffuse_solar(profile, clear, grid, el, (zg, Eb)) * kc       # single scatter, Kasten-Czeplak cloud factor
        E_sun_z = (zg, Eb * kc)
        sun_sky = (el, E_sun_z)
    L_clear = pp.sky_radiance(profile, clear, grid, diffus_el)
    cl = None
    if Cc > 0:
        cl = pp.Hydrometeors(**{**clear.__dict__, "cloud_layers": [pp.CloudLayer(
            a.cloud_base_m / 1000, a.cloud_base_m / 1000 + 0.5)]})
        L_over = pp.sky_radiance(profile, cl, grid, diffus_el)
    else:
        L_over = L_clear
    E_sky = np.pi * ((1 - Cc) * L_clear + Cc * L_over) + E_dif
    glow = ns.airglow_radiance_nu(grid.nu, site.airglow_scale) if not day else None     # above the atmosphere, zenith
    rows = []
    for e in SKY_ELEV_TABLE:
        Lc = pp.sky_radiance(profile, clear, grid, e, sun=sun_sky)
        Lo = pp.sky_radiance(profile, cl, grid, e, sun=sun_sky) if Cc > 0 else Lc
        row = (1 - Cc) * Lc + Cc * Lo
        if glow is not None:
            row = row + glow * ns.van_rhijn(e) * pp.slant_transmittance_to_space(profile, clear, grid, e)
        rows.append(row)
    sky_table = np.array(rows)
    if glow is not None:        # airglow irradiance on the ground: pi x radiance at the diffusivity elevation
        E_sky = E_sky + np.pi * glow * ns.van_rhijn(diffus_el) * pp.slant_transmittance_to_space(profile, clear, grid, diffus_el)
    if day:
        E_sun_norm = E_sun_z[1][0]
        E_sun_horiz = E_sun_norm * np.sin(np.radians(el))
    else:
        E_sun_norm = np.zeros_like(grid.nu); E_sun_horiz = np.zeros_like(grid.nu)
    if site.moon_illuminated_fraction > 0 and site.moon_elevation_deg > 1.0 and not day:
        T_m = pp.slant_transmittance_to_space(profile, clear, grid, site.moon_elevation_deg)
        E_sun_horiz = E_sun_horiz + (ns.MOON_FULL_RATIO * ns.moon_phase_factor(site.moon_illuminated_fraction) * E0 * T_m
                                     * np.sin(np.radians(site.moon_elevation_deg)))
    return AtmosState(key, grid, weather, p0, hour, T_air, profile, hydro, el, az, E_sky, sky_table,
                      E_sun_norm, E_sun_horiz, E_sun_z)


def atmos_stage(cfg: Config) -> tuple[AtmosState, bool]:
    key = atmos_key(cfg)
    return ATMOS_CACHE.get(key, lambda: _compute_atmos(cfg, key))


# ============================================================================ stage 3: paths
@dataclass
class PathEntry:
    range_km: float
    valid: bool                       # False when the range is shorter than the sensor altitude
    depression_deg: float = np.nan
    tau: np.ndarray | None = None     # (n_nu,) transmittance sensor -> target
    L_path: np.ndarray | None = None  # (n_nu,) path radiance [W m^-2 sr^-1 (cm^-1)^-1]
    turb_integral: float = 0.0        # weighted Cn^2 path integral [m^(1/3)] (see propagation)
    # What is seen *behind* the target along the same line of sight.  "same": the ground at the target's range
    # (a target on the ground); "ground": the ground beyond an airborne target; "sky": the atmosphere out to space.
    bg_kind: str = "same"
    bg_tau: np.ndarray | None = None      # transmittance sensor -> background (ground kinds)
    bg_L_path: np.ndarray | None = None   # path radiance sensor -> background / to space


def path_geometry(cfg: Config, R_km: float) -> tuple[atm.PathGeometry, float]:
    """Line of sight from the sensor to the aim point (target mid-height) at slant range ``R_km``."""
    p = cfg.platform
    h_s = p.altitude_agl_m / 1000.0
    h_t = target_aim_height_km(cfg)
    dep = float(atm.depression_for_range(h_s, h_t, R_km)) if p.mode == "fixed_altitude" else p.depression_deg
    return atm.make_path(h_s, dep, R_km), dep


def target_aim_height_km(cfg: Config) -> float:
    """Height of the aim point (target mid-height) above the ground [km]."""
    t = cfg.scene.target
    return (t.altitude_agl_m + 0.5 * t.height_m) / 1000.0


def background_kind(cfg: Config, dep_deg: float) -> str:
    """What lies behind the target along the line of sight: "same" (target on the ground), "ground" or "sky"."""
    if cfg.scene.target.altitude_agl_m <= 0.0 or cfg.platform.mode != "fixed_altitude":
        return "same"
    h_s = cfg.platform.altitude_agl_m / 1000.0
    if dep_deg > 0:
        try:
            atm.range_to_height(h_s, dep_deg, 0.0)
            return "ground"
        except ValueError:
            pass
    return "sky"


def scatter_cos(cfg: Config, atmos: AtmosState, dep_deg: float) -> float:
    """Cosine of the solar scattering angle for a line of sight at depression ``dep_deg``."""
    el, az = np.radians(atmos.sun_el), np.radians(atmos.sun_az)
    s = np.array([np.cos(el) * np.sin(az), np.cos(el) * np.cos(az), np.sin(el)])      # E,N,U
    a = np.radians(cfg.platform.los_azimuth_deg); d = np.radians(dep_deg)
    v = np.array([np.cos(d) * np.sin(a), np.cos(d) * np.cos(a), -np.sin(d)])
    return float(np.dot(s, v))


def _path_base_key(cfg: Config, atmos: AtmosState) -> dict:
    p = cfg.platform
    return dict(atmos=atmos.key, alt=p.altitude_agl_m, mode=p.mode, dep=p.depression_deg,
                h_t=cfg.scene.target.height_m, az=p.los_azimuth_deg, cn2=cfg.atmosphere.cn2_surface,
                alt_t=cfg.scene.target.altitude_agl_m)


SKY_TOP_KM = 50.0


def _compute_path(cfg: Config, atmos: AtmosState, R: float) -> PathEntry:
    p = cfg.platform
    h_s = p.altitude_agl_m / 1000.0
    if p.mode == "fixed_altitude" and R < abs(h_s - cfg.scene.target.altitude_agl_m / 1000.0) - 1e-6:
        return PathEntry(R, False)
    geom, dep = path_geometry(cfg, R)
    sun = atmos.sun_el > 1
    cos_s = scatter_cos(cfg, atmos, dep) if sun else None
    ps = pp.integrate_path(atmos.profile, atmos.hydro, geom, atmos.grid,
                           E_sun_z=atmos.E_sun_z if sun else None, cos_theta_scatter=cos_s)
    I = pp.turbulence_path_integral(geom, cfg.atmosphere.cn2_surface, atmos.sun_el < 0)
    tau, Lp = ps.tau_total[-1].copy(), ps.L_path[-1].copy()
    kind = background_kind(cfg, dep)
    if kind == "same":
        return PathEntry(R, True, dep, tau, Lp, I, "same", tau, Lp)
    if kind == "ground":
        R_bg = atm.range_to_height(h_s, dep, 0.0)
        geom_b = atm.make_path(h_s, dep, R_bg, max_ds_km=2.0, max_dz_km=0.1)
    else:
        R_bg = atm.range_to_height(h_s, dep, SKY_TOP_KM)
        geom_b = atm.make_path(h_s, dep, R_bg, max_ds_km=2.0, max_dz_km=0.1)
    pb = pp.integrate_path(atmos.profile, atmos.hydro, geom_b, atmos.grid,
                           E_sun_z=atmos.E_sun_z if sun else None, cos_theta_scatter=cos_s)
    return PathEntry(R, True, dep, tau, Lp, I, kind, pb.tau_total[-1].copy(), pb.L_path[-1].copy())


def background_apparent(paths, Lb):
    """Apparent background radiance and its surface-signal base, one row per path.

    ``Lb`` is the ground's surface-leaving radiance (rows match ``paths``).  Returns ``(La_b, base)``:
    ``La_b`` is what the sensor sees behind the target (ground through its own path, or sky path radiance);
    ``base`` is the part clutter scales with (the attenuated ground signal, or the sky radiance itself).
    For a target on the ground this is exactly ``tau Lb + L_path`` and ``tau Lb``.
    """
    Lb = np.asarray(Lb)
    surf = np.array([p.bg_kind != "sky" for p in paths], float)[:, None]
    tau_b = np.stack([p.bg_tau for p in paths])
    Lp_b = np.stack([p.bg_L_path for p in paths])
    La_b = tau_b * (surf * Lb) + Lp_b
    base = np.where(surf > 0, tau_b * Lb, Lp_b)
    return La_b, base, surf[:, 0] > 0


def path_stage(cfg: Config, atmos: AtmosState, ranges_km, cancel=None) -> tuple[list[PathEntry], int]:
    """Path spectra for every range (cached per range).  Returns (entries, n_cache_hits)."""
    base = _path_base_key(cfg, atmos)
    out, hits = [], 0
    for R in np.asarray(ranges_km, float):
        _check(cancel)
        R = float(R)
        entry, hit = PATH_CACHE.get(stable_hash({**base, "R": R}), lambda R=R: _compute_path(cfg, atmos, R))
        out.append(entry); hits += hit
    return out, hits


# ============================================================================ stage 4: sensor
@dataclass
class Results:
    name: str
    cfg: Config
    range_km: np.ndarray
    data: dict
    fom: dict
    meta: dict
    timing: dict = field(default_factory=dict)      # per-stage wall time [ms] and cache hits

    def __getitem__(self, k):
        return self.data[k]


RESULT_KEYS = ["tau_band", "Lpath_band", "dL_app", "dT_app_K", "frac", "t_int_ms", "N_t", "N_b", "dN", "sigma",
               "snr", "pd", "resp_e_K", "resp_dl_K", "sigma_shot", "sigma_dark", "sigma_read", "sigma_quant",
               "sigma_fpn", "ttp_n", "ttp_p", "depression_deg", "ifov_footprint_m", "pix_on_target", "r0_m",
               "well_fill", "snr_full", "sigma_clutter", "scr"]


RESULT_UNITS = {
    "tau_band": "", "Lpath_band": "W m⁻² sr⁻¹ (cm⁻¹)⁻¹", "dL_app": "W m⁻² sr⁻¹ (cm⁻¹)⁻¹", "dT_app_K": "K", "frac": "",
    "t_int_ms": "ms", "N_t": "e⁻", "N_b": "e⁻", "dN": "e⁻", "sigma": "e⁻", "snr": "", "pd": "", "resp_e_K": "e⁻/K",
    "resp_dl_K": "DN/K", "sigma_shot": "e⁻", "sigma_dark": "e⁻", "sigma_read": "e⁻", "sigma_quant": "e⁻",
    "sigma_fpn": "e⁻", "ttp_n": "cycles", "ttp_p": "", "depression_deg": "deg", "ifov_footprint_m": "m",
    "pix_on_target": "px", "r0_m": "m", "well_fill": "", "snr_full": "", "sigma_clutter": "e⁻", "scr": "",
}
"""Units of ``Results.data`` arrays.  For thermal detectors ``dN``/``sigma``/``resp_e_K`` are in
band-weighted radiance (W m⁻² sr⁻¹) instead of electrons."""


def sensor_figures_of_merit(cfg: Config, det: Detector, opt: Optics) -> dict:
    """Lab figures of merit plus focal-plane geometry derived from ``detector.format_px``."""
    fom = det.figures_of_merit()
    nx, ny = (int(v) for v in cfg.detector.format_px)
    p = cfg.detector.pitch_um * 1e-6
    f = cfg.optics.focal_length_m
    fom.update(fpa_width_mm=nx * p * 1e3, fpa_height_mm=ny * p * 1e3,
               fov_h_deg=float(np.degrees(2 * np.arctan(nx * p / (2 * f)))),
               fov_v_deg=float(np.degrees(2 * np.arctan(ny * p / (2 * f)))))
    return fom


def face_areas(cfg: Config, dep_deg: float) -> dict[str, float]:
    """Visible projected area [m^2] of each face of the target box (and the hot spot) seen from the sensor.

    The box has long axis L, width W, height H; the aspect angle a is between the long axis and the horizontal
    line of sight (0 = nose-on, 180 = tail-on) and d is the depression angle.  A face of area A and outward
    normal n shows A max(0, n . s) to a sensor in direction s, so (by hand): nose W H cos d max(cos a, 0), tail
    W H cos d max(-cos a, 0), the near side L H cos d sin a, the top L W max(sin d, 0), the bottom L W max(-sin d, 0) (d < 0 when the sensor is below the target).  A convex box's silhouette area is the
    sum of these.  The hot spot (area A_h, capped at the end-face area) sits on one end face and replaces
    its own area there.
    """
    t = cfg.scene.target
    d, a = np.radians(float(dep_deg)), np.radians(t.aspect_deg)
    cd, sd = np.cos(d), np.sin(d)
    end = t.width_m * t.height_m
    nose = end * cd * max(np.cos(a), 0.0)
    tail = end * cd * max(-np.cos(a), 0.0)
    out = dict(nose=nose, tail=tail, side=t.length_m * t.height_m * cd * abs(np.sin(a)),
               top=t.length_m * t.width_m * max(sd, 0.0), bottom=t.length_m * t.width_m * max(-sd, 0.0))
    hot = 0.0
    if t.hotspot_area_m2 > 0.0:
        hot = min(t.hotspot_area_m2, end) * (nose / end if t.hotspot_face == "nose" else tail / end)
        out[t.hotspot_face] -= hot
    out["hotspot"] = hot
    return out


def _bounding_box_m(cfg: Config, dep_deg):
    t = cfg.scene.target
    d, a = np.radians(dep_deg), np.radians(t.aspect_deg)
    across = t.length_m * abs(np.sin(a)) + t.width_m * abs(np.cos(a))
    along = t.length_m * abs(np.cos(a)) + t.width_m * abs(np.sin(a))
    return across, along * np.abs(np.sin(d)) + t.height_m * np.cos(d)


def target_geometry(cfg: Config, dep_deg, R_km):
    """Projected target angular width, height [rad] and area [m^2] seen at depression ``dep_deg``.

    The silhouette of the box is a hexagon in general; the detection chain samples a rectangle, so the
    bounding rectangle is shrunk to the *equal-area* rectangle (both sides times sqrt(silhouette / bounding
    area)).  Nose-on and broadside views, and the default aspect 0, fill the bounding rectangle exactly
    (fill = 1), so those are unchanged.
    """
    across, vert = _bounding_box_m(cfg, np.asarray(dep_deg, float))
    dep = np.atleast_1d(np.asarray(dep_deg, float))
    sil = np.array([sum(face_areas(cfg, x).values()) for x in dep])
    fill = np.clip(sil / np.maximum(np.atleast_1d(across * vert), 1e-30), 0.0, 1.0)
    fill = np.where(fill > 1 - 1e-9, 1.0, fill)
    if np.ndim(dep_deg) == 0:
        fill = float(fill[0])
    k = np.sqrt(fill)
    w = across * k / (np.asarray(R_km) * 1e3)
    h = vert * k / (np.asarray(R_km) * 1e3)
    return w, h, w * h * (np.asarray(R_km) * 1e3) ** 2


def target_radiance_parts(cfg: Config, g, mat_tg, T_tg: float, ill, dep_deg: float, *, d_eps: float = 0.0, dT: float = 0.0):
    """Surface-leaving radiance of the target as the area-weighted sum over its visible faces and hot spot.

    Returns ``(L, parts)`` where ``parts`` lists ``dict(name, weight, L)`` (weights sum to 1).  Faces with the same
    material and temperature offset are merged; with the defaults every face is the target material at the
    skin temperature, and the result is exactly the single-surface radiance.  ``dT`` shifts every skin face
    (not the hot spot); ``d_eps`` is the emissivity offset of the uncertainty ensemble.
    """
    t = cfg.scene.target
    areas = face_areas(cfg, dep_deg)
    total = sum(areas.values())
    groups: dict = {}
    for name in ("nose", "tail", "side", "top", "bottom"):
        if areas[name] <= 0.0:
            continue
        f = getattr(t, name)
        key = (f.material, f.delta_t_k)
        groups.setdefault(key, [[], 0.0])
        groups[key][0].append(name)
        groups[key][1] += areas[name]
    parts = []
    for (mname, dtk), (names, area) in groups.items():
        mat = mat_tg if mname == "same_as_target" else _with_emissivity_offset(resolve_material(cfg, mname), d_eps)
        parts.append(dict(name="+".join(names), weight=area / total,
                          L=sc.surface_leaving_radiance(g, mat, T_tg + dtk + dT, ill, dep_deg)))
    if areas["hotspot"] > 0.0:
        parts.append(dict(name="hot spot", weight=areas["hotspot"] / total,
                          L=t.hotspot_emissivity * planck_nu(g.nu, t.hotspot_temperature_k)))
    if len(parts) == 1:
        return parts[0]["L"], [dict(parts[0], weight=1.0)]
    L = sum(p["weight"] * p["L"] for p in parts)
    return L, parts


def target_radiance(cfg, g, mat_tg, T_tg, ill, dep_deg, **kw):
    return target_radiance_parts(cfg, g, mat_tg, T_tg, ill, dep_deg, **kw)[0]


def view_geometry(cfg: Config, R_km: float, dep_deg: float, ifov: float) -> dict:
    """Camera/target geometry at one range, for drawing (flat-earth display; metres and degrees).

    ``top``: plan view, sensor at the origin looking along +y, target box corners.  ``side``: vertical
    plane through the line of sight, x = ground distance, y = height.  ``fov``: the focal-plane view,
    target silhouette as fractions of the field of view.
    """
    t, p = cfg.scene.target, cfg.platform
    nx, ny = (int(v) for v in cfg.detector.format_px)
    fov_h = 2 * np.arctan(nx * ifov / 2); fov_v = 2 * np.arctan(ny * ifov / 2)
    d, a = np.radians(dep_deg), np.radians(t.aspect_deg)
    ground = R_km * 1e3 * np.cos(d)
    u = np.array([np.sin(a), np.cos(a)]); v = np.array([np.cos(a), -np.sin(a)])
    c = np.array([0.0, ground])
    corners = [(c + sx * t.length_m / 2 * u + sy * t.width_m / 2 * v).tolist() for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    tw, th, _ = target_geometry(cfg, dep_deg, R_km)
    areas = face_areas(cfg, dep_deg)
    return dict(
        range_km=float(R_km), ground_range_m=float(ground), sensor_alt_m=p.altitude_agl_m,
        target_alt_m=float(1e3 * target_aim_height_km(cfg)), background=background_kind(cfg, dep_deg),
        background_ground_range_m=(float(1e3 * atm.range_to_height(p.altitude_agl_m / 1000.0, dep_deg, 0.0) * np.cos(d))
                                   if background_kind(cfg, dep_deg) == "ground" else None),
        ground_elevation_m=p.ground_elevation_m, depression_deg=float(dep_deg), look_azimuth_deg=p.los_azimuth_deg,
        aspect_deg=t.aspect_deg, target=dict(length_m=t.length_m, width_m=t.width_m, height_m=t.height_m),
        fov_h_deg=float(np.degrees(fov_h)), fov_v_deg=float(np.degrees(fov_v)),
        top=dict(corners=corners, target_xy=c.tolist()),
        footprint_m=dict(across=float(tw * R_km * 1e3), vertical_extent=float(th * R_km * 1e3)),
        faces={k: float(v) / max(sum(areas.values()), 1e-30) for k, v in areas.items()},
        silhouette_m2=float(sum(areas.values())),
        hotspot=dict(area_m2=float(t.hotspot_area_m2), face=t.hotspot_face),
        fov=dict(frac_w=float(tw / fov_h), frac_h=float(th / fov_v), pix_w=float(tw / ifov), pix_h=float(th / ifov),
                 nx=nx, ny=ny),
    )


@dataclass(frozen=True)
class Perturbation:
    """Offsets applied at the sensor stage for an uncertainty ensemble (see :mod:`irsense.uncertainty`).

    Temperatures and emissivities change the surface-leaving radiance only (the thermal state is not
    re-solved); ``turb_scale`` multiplies the path-integrated Cn^2, so r0 scales as turb_scale^(-3/5).
    """
    dT_bg_k: float = 0.0
    dT_tg_k: float = 0.0
    d_eps_bg: float = 0.0
    d_eps_tg: float = 0.0
    turb_scale: float = 1.0


def _with_emissivity_offset(m: sc.Material, d: float) -> sc.Material:
    if d == 0.0:
        return m
    from dataclasses import replace
    return replace(m, eps_tab=np.clip(m.eps_tab + d, 0.0, 1.0))


def sensor_stage(cfg: Config, thermal: ThermalState, atmos: AtmosState, paths: list[PathEntry],
                 det: Detector | None = None, opt: Optics | None = None, cancel=None,
                 perturb: Perturbation | None = None):
    g = atmos.grid
    opt = opt or Optics(cfg.optics, cfg.detector.pitch_um)
    det = det or Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    lam_s, lam_w = effective_wavelengths(g, det)
    T_bg, T_tg = thermal.temperatures(cfg, atmos.hour)
    mat_bg, mat_tg = thermal.bg, thermal.tg
    if perturb is not None:
        T_bg, T_tg = T_bg + perturb.dT_bg_k, T_tg + perturb.dT_tg_k
        mat_bg = _with_emissivity_offset(mat_bg, perturb.d_eps_bg)
        mat_tg = _with_emissivity_offset(mat_tg, perturb.d_eps_tg)
    ranges = np.array([p.range_km for p in paths], float)
    out = {k: np.full(ranges.size, np.nan) for k in RESULT_KEYS}
    kpfa = detection_threshold(cfg)
    is_thermal = cfg.detector.kind == "thermal"
    night = atmos.sun_el < 0
    fom = sensor_figures_of_merit(cfg, det, opt)
    idx = np.array([i for i, p in enumerate(paths) if p.valid], int)
    meta = dict(T_bg_K=T_bg, T_tg_K=T_tg, sun_el=atmos.sun_el, sun_az=atmos.sun_az, hour=atmos.hour,
                T_air_K=atmos.T_air, band=cfg.band.name, thermal_kind=cfg.detector.kind, threshold_sigma=kpfa)
    if idx.size == 0:
        return out, fom, meta
    R = ranges[idx]
    dep = np.array([paths[i].depression_deg for i in idx])
    tau = np.stack([paths[i].tau for i in idx])
    Lp = np.stack([paths[i].L_path for i in idx])
    turb = [paths[i].turb_integral * (perturb.turb_scale if perturb is not None else 1.0) for i in idx]

    # surface-leaving radiance seen at each range's depression angle
    ills = [atmos.illumination(d) for d in dep]
    d_eps = perturb.d_eps_tg if perturb is not None else 0.0
    Lt = np.stack([target_radiance(cfg, g, mat_tg, T_tg, il, d, d_eps=d_eps) for il, d in zip(ills, dep)])
    Lb = np.stack([sc.surface_leaving_radiance(g, mat_bg, T_bg, il, d) for il, d in zip(ills, dep)])
    La_t = tau * Lt + Lp
    La_b, bg_base, bg_surf = background_apparent([paths[i] for i in idx], Lb)
    band_w = det.S
    dLw = g.integrate(band_w * (La_t - La_b))
    filt_norm = float(g.integrate(band_w))
    w_tau = np.where(bg_surf[:, None], Lb, Lt)           # weight by the background; by the target when there is no ground behind it
    out["tau_band"][idx] = g.integrate(band_w * tau * w_tau) / np.maximum(g.integrate(band_w * w_tau), 1e-30)
    out["Lpath_band"][idx] = g.integrate(band_w * Lp) / filt_norm
    out["dL_app"][idx] = dLw / filt_norm
    out["depression_deg"][idx] = dep
    out["dT_app_K"][idx] = out["dL_app"][idx] / dL_dT_band(g, band_w / filt_norm, 300.0)

    # target sampling: PSF x pixel x phase at each range
    tw, th, area = target_geometry(cfg, dep, R)
    r0s = [[pp.fried_from_integral(I, lam) for lam in lam_s] for I in turb]
    out["r0_m"][idx] = [r[2] for r in r0s]
    rb = det.rate_from_radiance(La_b)
    t_est = det.integration_time_s(rb) if not is_thermal else np.zeros(idx.size)
    exp_blur = exp_smear_rad(cfg)
    active = np.sqrt(cfg.detector.fill_factor)
    F = np.empty(idx.size)
    for j in range(idx.size):
        _check(cancel)
        def radial(nu, r0=r0s[j]):
            return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=0.0, pixel_active=1.0, include_pixel=False)
        F[j] = peak_pixel_fraction(tw[j], th[j], opt.ifov, radial, smear_rad=cfg.optics.los_rate_urad_s * 1e-6 * t_est[j],
                                   active_width=active, phase_mode=cfg.processing.phase_mode, exp_smear_rad=exp_blur)
    out["frac"][idx] = F
    out["ifov_footprint_m"][idx] = opt.ifov * R * 1e3
    out["pix_on_target"][idx] = area / (opt.ifov * R * 1e3) ** 2
    nfr = cfg.processing.frames_integrated
    clutter_on = cfg.scene.clutter_rms_fraction > 0.0
    gfrac = np.zeros(idx.size)                       # filtered clutter rms / fine-scale rms, per range
    if clutter_on:
        for j in range(idx.size):
            _check(cancel)
            def mtf_c(nu, r0=r0s[j], te=float(t_est[j])):
                return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=te, pixel_active=active,
                                      exp_smear_rad=exp_blur)
            n_t = max(tw[j], th[j]) / opt.ifov
            win_px = max(cfg.processing.clutter_window_px, 3.0 * n_t)
            gfrac[j] = filtered_fraction(cfg.scene.clutter_corr_length_m / (R[j] * 1e3), cfg.scene.clutter_exponent, mtf_c,
                                         opt.ifov, 0.5 * win_px * opt.ifov)
    cfrac = cfg.scene.clutter_rms_fraction * gfrac
    if is_thermal:
        nedl = fom["NETD_mK"] * 1e-3 * fom["dL_dT"]            # weighted-radiance noise equivalent
        sigma = nedl / np.sqrt(nfr)
        dN = F * dLw
        sig_c = cfrac * g.integrate(band_w * bg_base)           # clutter in the same weighted-radiance units
        sigma_tot = np.hypot(sigma, sig_c)
        snr_full = dLw / sigma_tot
        snr = dN / sigma_tot
        out["sigma"][idx] = sigma_tot; out["dN"][idx] = dN
        if clutter_on:
            out["sigma_clutter"][idx], out["scr"][idx] = sig_c, dN / np.maximum(sig_c, 1e-300)
        out["resp_e_K"][idx] = F * fom["dL_dT"]                 # units: weighted radiance / K
    else:
        rt = det.rate_from_radiance(La_t)
        t = det.integration_time_s(rb)
        out["t_int_ms"][idx] = t * 1e3
        Nb, Nt = rb * t, rt * t
        dN = F * (Nt - Nb)
        nb = det.noise(Nb + F * (Nt - Nb), t, nfr)
        sig_c = cfrac * det.rate_from_radiance(bg_base) * t     # clutter electrons (static: not reduced by averaging)
        snr = dN / np.hypot(nb.total, sig_c)
        if clutter_on:
            out["sigma_clutter"][idx], out["scr"][idx] = sig_c, dN / np.maximum(sig_c, 1e-300)
        out["N_t"][idx], out["N_b"][idx], out["dN"][idx], out["sigma"][idx] = Nt, Nb, dN, np.hypot(nb.total, sig_c)
        out["sigma_shot"][idx], out["sigma_dark"][idx], out["sigma_read"][idx] = nb.shot, nb.dark_shot, nb.read
        out["sigma_quant"][idx], out["sigma_fpn"][idx] = nb.quant, nb.fpn
        out["well_fill"][idx] = nb.mean_e / cfg.detector.full_well_e
        snr_full = (Nt - Nb) / np.hypot(det.noise(Nt, t, nfr).total, sig_c)
        # end-to-end responsivity: apparent signal change per K of target temperature
        dT = 0.5
        Lt2 = np.stack([target_radiance(cfg, g, mat_tg, T_tg, il, d, d_eps=d_eps, dT=dT) for il, d in zip(ills, dep)])
        Lt1 = np.stack([target_radiance(cfg, g, mat_tg, T_tg, il, d, d_eps=d_eps, dT=-dT) for il, d in zip(ills, dep)])
        rr = (det.rate_from_radiance(tau * Lt2 + Lp) - det.rate_from_radiance(tau * Lt1 + Lp)) * t
        out["resp_e_K"][idx] = F * rr
        out["resp_dl_K"][idx] = F * rr / det.lsb_e
    out["snr_full"][idx] = snr_full
    out["snr"][idx] = snr                                       # signed: + hotter than background
    out["pd"][idx] = norm.sf(kpfa - effective_snr(cfg, snr))
    if cfg.processing.ttp_enabled:
        for j in range(idx.size):
            _check(cancel)
            def mtf_full(nu, r0=r0s[j], te=float(t_est[j])):
                return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=te, pixel_active=active,
                                      exp_smear_rad=exp_blur)
            n_res, ptask = ttp_probability(float(effective_snr(cfg, snr_full[j])), mtf_full, opt.ifov, area[j], R[j],
                                           cfg.processing.task_v50, cfg.processing.ttp_snr_threshold,
                                           cfg.processing.ttp_xi_max_cyc_mrad)
            out["ttp_n"][idx[j]], out["ttp_p"][idx[j]] = n_res, ptask
    return out, fom, meta


# ============================================================================ entry point
def evaluate(cfg: Config, ranges_km=None, *, fidelity: str = "full", cancel: Callable[[], bool] | None = None,
             thermal: ThermalState | None = None, atmos: AtmosState | None = None,
             det: Detector | None = None, opt: Optics | None = None,
             perturb: Perturbation | None = None) -> Results:
    """Evaluate ``cfg`` at ``ranges_km`` (default: the config's range sweep).

    ``fidelity="preview"`` keeps every second range (see :func:`preview_ranges`) and, if the full
    thermal state is not cached yet, uses a shortened thermal spin-up.  ``cancel`` is polled between
    stages and ranges; when it returns True, :class:`Cancelled` is raised.
    """
    if fidelity not in FIDELITIES:
        raise ValueError(f"fidelity must be one of {FIDELITIES}")
    ranges = default_ranges(cfg) if ranges_km is None else np.atleast_1d(np.asarray(ranges_km, float))
    if fidelity == "preview":
        ranges = preview_ranges(ranges)
    timing: dict = {}
    t0 = time.perf_counter()
    _check(cancel)
    hit_th = True
    if thermal is None:
        thermal, hit_th = thermal_stage(cfg, fidelity)
    t1 = time.perf_counter()
    _check(cancel)
    hit_at = True
    if atmos is None:
        atmos, hit_at = atmos_stage(cfg)
    t2 = time.perf_counter()
    paths, path_hits = path_stage(cfg, atmos, ranges, cancel)
    t3 = time.perf_counter()
    data, fom, meta = sensor_stage(cfg, thermal, atmos, paths, det, opt, cancel, perturb)
    t4 = time.perf_counter()
    timing = dict(thermal_ms=1e3 * (t1 - t0), atmosphere_ms=1e3 * (t2 - t1), paths_ms=1e3 * (t3 - t2),
                  sensor_ms=1e3 * (t4 - t3), total_ms=1e3 * (t4 - t0), thermal_cached=hit_th,
                  atmosphere_cached=hit_at, path_cache_hits=path_hits, n_ranges=int(ranges.size))
    meta.update(fidelity=fidelity, thermal_relaxed=thermal.relaxed)
    return Results(cfg.name, cfg, ranges, data, fom, meta, timing)


# ============================================================================ headline metrics
def range_at_pd(range_km, pd, level: float) -> dict:
    """Detection range at ``level``: where Pd first falls below ``level`` going outward.

    Interpolated linearly in log(range) between the bracketing samples.  ``status`` is
    ``"within"`` (crossing found), ``"beyond"`` (Pd >= level at the longest range; value = that
    range, a lower bound) or ``"never"`` (Pd < level at the shortest valid range; value None).
    """
    r = np.asarray(range_km, float); p = np.asarray(pd, float)
    ok = np.isfinite(p)
    r, p = r[ok], p[ok]
    if r.size == 0 or p[0] < level:
        return dict(value_km=None, status="never", level=level)
    below = np.nonzero(p < level)[0]
    if below.size == 0:
        return dict(value_km=float(r[-1]), status="beyond", level=level)
    j = below[0]
    x0, x1, y0, y1 = np.log(r[j - 1]), np.log(r[j]), p[j - 1], p[j]
    x = x0 + (level - y0) * (x1 - x0) / (y1 - y0) if y1 != y0 else x1
    return dict(value_km=float(np.exp(x)), status="within", level=level)


def _jsonable(v):
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if np.isfinite(v) else None
    if isinstance(v, np.ndarray):
        return [_jsonable(x) for x in v.tolist()]
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def results_to_dict(res: Results) -> dict:
    """JSON-able form of a result (NaN and inf become null), with units and headline metrics."""
    units = dict(RESULT_UNITS)
    if res.cfg.detector.kind == "thermal":
        units.update(dN="W m⁻² sr⁻¹", sigma="W m⁻² sr⁻¹", resp_e_K="W m⁻² sr⁻¹ K⁻¹")
    return dict(name=res.name, range_km=_jsonable(res.range_km), data=_jsonable(res.data), units=units,
                fom=_jsonable(res.fom), meta=_jsonable(res.meta), headline=_jsonable(headline(res)),
                timing=_jsonable(res.timing))


def headline(res: Results) -> dict:
    return {"range_pd50": range_at_pd(res.range_km, res["pd"], 0.5),
            "range_pd90": range_at_pd(res.range_km, res["pd"], 0.9)}


# ============================================================================ single-range detail
def _per_um(L_nu, lam_um):
    """Spectral radiance per cm^-1 -> per µm (|dν/dλ| = 1e4 / λ² cm^-1 per µm)."""
    return L_nu * 1e4 / lam_um ** 2


def _crossings(hours, y):
    """Hours where ``y`` changes sign, linearly interpolated (periodic over 24 h)."""
    out = []
    h = np.append(hours, hours[0] + 24.0); v = np.append(y, y[0])
    for i in range(h.size - 1):
        if v[i] == 0:
            out.append(float(h[i] % 24.0))
        elif v[i] * v[i + 1] < 0:
            out.append(float((h[i] + (h[i + 1] - h[i]) * v[i] / (v[i] - v[i + 1])) % 24.0))
    return out


def diurnal(cfg: Config, thermal: ThermalState | None = None, n: int = 97) -> dict:
    """24 h ground, target and air temperatures, sun elevation and thermal-crossover times.

    Indexes the thermal state (stage 1; the full-fidelity one unless ``thermal`` is given); no
    radiative transfer is run.  Cached on the inputs the curves depend on (scene, weather, site
    latitude and day, ground pressure); ``local_hour`` is only echoed back.
    """
    thermal = thermal or thermal_stage(cfg)[0]
    d = cfg.to_dict()
    d["scene"]["target"].pop("temperature_sigma_k", None)      # only the uncertainty band uses it
    key = stable_hash({"scene": d["scene"], "atmosphere": d["atmosphere"], "lat": cfg.site.lat_deg,
                       "doy": cfg.site.day_of_year, "p0": ground_pressure_hpa(cfg), "relaxed": thermal.relaxed, "n": n})

    def compute():
        hours = np.linspace(0.0, 24.0, n)
        weather = make_weather(cfg)
        T_bg = np.array([thermal.bg_diurnal.T_at(h) for h in hours])
        T_tg = np.array([thermal.temperatures(cfg, h)[1] for h in hours])
        sun = np.array([sc.sun_position(cfg.site.lat_deg, cfg.site.day_of_year, h)[0] for h in hours])
        dT = T_tg - T_bg
        return freeze(dict(hours=hours, T_bg_K=T_bg, T_tg_K=T_tg, T_air_K=np.array([weather.air_temp_k(h) for h in hours]),
                           dT_K=dT, sun_el_deg=sun,
                           crossover_hours=_crossings(hours[:-1], dT[:-1]) if np.ptp(dT) > 0 else [],
                           sunrise_sunset_hours=_crossings(hours[:-1], sun[:-1]),
                           target_mode=cfg.scene.target.temperature_mode))

    out, _ = DIURNAL_CACHE.get(key, compute)
    return dict(out, hour=cfg.site.local_hour)


def render_image(cfg: Config, thermal: ThermalState, atmos: AtmosState, R_km: float, seed: int = 1,
                 det: Detector | None = None, opt: Optics | None = None):
    """Synthetic single-pixel-sampled image of the target at slant range ``R_km`` (electrons per frame).

    Photon detectors: per pixel, the mean charge is background + target fraction x (target - background)
    plus optics self-emission and dark charge; temporal noise is Poisson (shot, dark) plus Gaussian read
    noise, averaged over ``frames_integrated`` frames (a sum of N Poisson draws is one Poisson draw of N
    times the mean, so the average is exact); residual FPN is a fixed per-pixel gain error
    (``fpn_fraction`` x photo-charge, not averaged); the ADC quantises to ``full_well / 2^bits``.
    Returns (image, noise-free mean image, target-fraction field, info dict).
    """
    g = atmos.grid
    opt = opt or Optics(cfg.optics, cfg.detector.pitch_um)
    det = det or Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    (path,), _ = path_stage(cfg, atmos, [R_km])
    if not path.valid:
        raise ValueError(f"range {R_km:g} km is shorter than the sensor altitude")
    dep = path.depression_deg
    T_bg, T_tg = thermal.temperatures(cfg, atmos.hour)
    ill = atmos.illumination(dep)
    La_t = path.tau * target_radiance(cfg, g, thermal.tg, T_tg, ill, dep) + path.L_path
    La_b = background_apparent([path], sc.surface_leaving_radiance(g, thermal.bg, T_bg, ill, dep)[None, :])[0][0]
    tw, th, area = target_geometry(cfg, dep, R_km)
    lam_s, lam_w = effective_wavelengths(g, det)
    r0s = [pp.fried_from_integral(path.turb_integral, lam) for lam in lam_s]
    is_thermal = cfg.detector.kind == "thermal"
    rb = float(det.rate_from_radiance(La_b)); rt = float(det.rate_from_radiance(La_t))
    t = det.integration_time_s(rb) if not is_thermal else 0.0
    radial = lambda nu: opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0s, t_int_s=0.0, pixel_active=1.0,  # noqa: E731
                                       include_pixel=False)
    F, field = peak_pixel_fraction(tw, th, opt.ifov, radial, smear_rad=cfg.optics.los_rate_urad_s * 1e-6 * t,
                                   active_width=np.sqrt(cfg.detector.fill_factor), phase_mode=cfg.processing.phase_mode,
                                   return_field=True, exp_smear_rad=exp_smear_rad(cfg))
    if field is None:                       # resolved target: area-weighted rectangle, blur negligible
        nx, ny = tw / opt.ifov, th / opt.ifov
        n = int(min(256, np.ceil(max(nx, ny) * 1.4) + 4))
        c = np.arange(n) - n / 2
        fx = np.clip(np.minimum(c + 1, nx / 2) - np.maximum(c, -nx / 2), 0, 1)
        fy = np.clip(np.minimum(c + 1, ny / 2) - np.maximum(c, -ny / 2), 0, 1)
        field = fy[:, None] * fx[None, :]
    field = np.clip(field, 0.0, 1.0)
    rng = np.random.default_rng(seed)
    nfr = cfg.processing.frames_integrated
    if is_thermal:
        fom = det.figures_of_merit()
        Nt = float(g.integrate(det.S * (La_t - La_b)))
        sigma = fom["NETD_mK"] * 1e-3 * fom["dL_dT"] / np.sqrt(nfr)
        mean = field * Nt
        img = mean + rng.normal(0, sigma, mean.shape)
        info = dict(unit="W m⁻² sr⁻¹", snr=float(F * Nt / sigma), background=0.0, sigma=float(sigma))
    else:
        Nb, Nt = rb * t, rt * t
        scene = Nb + field * (Nt - Nb)
        photo = scene + det.self_emission_rate() * t
        dark = det.dark_rate * t
        mean = photo + dark
        shot = rng.poisson(np.maximum(nfr * mean, 0)).astype(float) / nfr
        read = rng.normal(0, cfg.detector.read_noise_e / np.sqrt(nfr), mean.shape)
        gain = rng.normal(0, cfg.detector.fpn_fraction, mean.shape)        # fixed-pattern gain error
        img = shot + read + gain * photo
        img = np.clip(np.round(img / det.lsb_e), 0, 2 ** cfg.detector.adc_bits - 1) * det.lsb_e
        nb = det.noise(Nb + F * (Nt - Nb), t, nfr)
        info = dict(unit="e⁻", snr=float(F * (Nt - Nb) / nb.total), background=float(Nb + det.self_emission_rate() * t + dark),
                    sigma=float(nb.total), t_int_ms=float(t * 1e3))
    info.update(pix=float(area / (opt.ifov * R_km * 1e3) ** 2), frac=float(F), range_km=float(R_km), seed=int(seed),
                shape=list(img.shape))
    return img, mean, field, info


def _mtf_budget(cfg, opt, lam_s, lam_w, r0s, t_int_s):
    """MTF components at the band-centre wavelength and the polychromatic system MTF [cycles/mrad]."""
    from .optics import (mtf_diffraction, mtf_exponential_smear, mtf_jitter, mtf_pixel, mtf_smear, mtf_turbulence,
                         mtf_wfe)
    nyq = 1.0 / (2.0 * opt.ifov) / 1e3
    xi = np.linspace(0.0, 1.6 * nyq, 161)
    nu = xi * 1e3
    lam_c = float(np.sum(lam_s * lam_w))
    r0_c = float(np.interp(lam_c, lam_s, r0s)) if np.all(np.isfinite(r0s)) else np.inf
    o = cfg.optics
    comps = dict(
        diffraction=mtf_diffraction(nu, lam_c, opt.D, o.obscuration_ratio),
        wavefront=mtf_wfe(nu, lam_c, opt.D, o.wfe_rms_waves_at_band_center),
        turbulence=mtf_turbulence(nu, lam_c, r0_c, opt.D),
        jitter=mtf_jitter(nu, o.jitter_urad_rms * 1e-6),
        smear=mtf_smear(nu, o.los_rate_urad_s * 1e-6 * t_int_s) * mtf_exponential_smear(nu, exp_smear_rad(cfg)),
        pixel=mtf_pixel(nu, opt.ifov, np.sqrt(cfg.detector.fill_factor)),
    )
    system = opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0s, t_int_s=t_int_s,
                            pixel_active=np.sqrt(cfg.detector.fill_factor), exp_smear_rad=exp_smear_rad(cfg))
    return dict(xi_cyc_mrad=xi, nyquist_cyc_mrad=nyq, lambda_center_um=lam_c, components=comps, system=system)


def _ensquared_energy(cfg, opt, lam_s, lam_w, r0s, t_int_s):
    """Fraction of a point source's energy inside a centred square of side w pixels (optics + atmosphere +
    jitter + smear; the pixel aperture is the square itself).  PSF from the 2-D OTF by inverse FFT."""
    N, os_ = 256, 8
    dx = opt.ifov / os_
    f = np.fft.fftfreq(N, d=dx)
    fx, fy = np.meshgrid(f, f)
    rr = np.hypot(fx, fy)
    radii, inv = np.unique(rr, return_inverse=True)
    otf = opt.mtf_system(radii, lam_s, lam_w, r0_by_lam=r0s, t_int_s=0.0, pixel_active=1.0, include_pixel=False)
    otf = otf[inv.reshape(rr.shape)] * np.abs(np.sinc(fx * cfg.optics.los_rate_urad_s * 1e-6 * t_int_s))
    if exp_smear_rad(cfg) > 0:
        otf = otf / np.sqrt(1 + (2 * np.pi * fx * exp_smear_rad(cfg)) ** 2)
    psf = np.fft.fftshift(np.fft.ifft2(otf).real)
    psf = np.maximum(psf, 0); psf /= psf.sum()
    cum = np.zeros(N // 2)
    for k in range(N // 2):
        cum[k] = psf[N // 2 - k:N // 2 + k + 1, N // 2 - k:N // 2 + k + 1].sum()
    width_px = (2 * np.arange(N // 2) + 1) / os_
    keep = width_px <= 6.0
    w, e = width_px[keep], cum[keep]
    return dict(width_px=w, fraction=e, in_one_pixel=float(np.interp(1.0, w, e)))


def default_detail_range(cfg: Config) -> float:
    """Geometric mean of the range sweep, raised to just past the sensor altitude if needed."""
    r = cfg.platform.ranges
    R = float(np.sqrt(r.start_km * r.stop_km))
    if cfg.platform.mode == "fixed_altitude":
        R = max(R, cfg.platform.altitude_agl_m / 1000.0 * 1.01)
    return R


def detail(cfg: Config, R_km: float, *, seed: int = 1, thermal: ThermalState | None = None,
           atmos: AtmosState | None = None, det: Detector | None = None, opt: Optics | None = None) -> dict:
    """Everything the single-range plots need at slant range ``R_km``: spectra, electron budget,
    MTF budget, ensquared energy and a synthetic image (uses the cached stages)."""
    thermal = thermal or thermal_stage(cfg)[0]
    atmos = atmos or atmos_stage(cfg)[0]
    g = atmos.grid
    opt = opt or Optics(cfg.optics, cfg.detector.pitch_um)
    det = det or Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    (path,), _ = path_stage(cfg, atmos, [R_km])
    if not path.valid:
        return dict(range_km=float(R_km), valid=False)
    dep = path.depression_deg
    T_bg, T_tg = thermal.temperatures(cfg, atmos.hour)
    ill = atmos.illumination(dep)
    Lt, t_parts = target_radiance_parts(cfg, g, thermal.tg, T_tg, ill, dep)
    Lb = sc.surface_leaving_radiance(g, thermal.bg, T_bg, ill, dep)
    La_b, _base, has_ground = background_apparent([path], Lb[None, :])
    La_b, has_ground = La_b[0], bool(has_ground[0])
    Lb_s = Lb if has_ground else np.zeros_like(Lb)            # no ground behind a target seen against the sky
    tau, Lp = path.tau, path.L_path
    lam = g.lam_um
    order = np.argsort(lam)
    spectra = dict(lambda_um=lam[order], response=det.S[order], transmittance=tau[order],
                   target_W_m2_sr_um=_per_um(Lt, lam)[order], background_W_m2_sr_um=_per_um(Lb_s, lam)[order],
                   path_W_m2_sr_um=_per_um(Lp, lam)[order],
                   apparent_target_W_m2_sr_um=_per_um(tau * Lt + Lp, lam)[order],
                   apparent_background_W_m2_sr_um=_per_um(La_b, lam)[order],
                   band=[cfg.band.lambda_min_um, cfg.band.lambda_max_um],
                   target_faces=[dict(name=p_["name"], weight=float(p_["weight"]), W_m2_sr_um=_per_um(p_["weight"] * p_["L"], lam)[order])
                                 for p_ in t_parts] if len(t_parts) > 1 else [])
    lam_s, lam_w = effective_wavelengths(g, det)
    r0s = [pp.fried_from_integral(path.turb_integral, l_) for l_ in lam_s]
    is_thermal = cfg.detector.kind == "thermal"
    budget = None
    t = 0.0
    tw, th, area = target_geometry(cfg, dep, R_km)
    if not is_thermal:
        rate = lambda L: float(det.rate_from_radiance(L))  # noqa: E731
        rb = rate(La_b)
        t = det.integration_time_s(rb)
        radial = lambda nu: opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0s, t_int_s=0.0, pixel_active=1.0,  # noqa: E731
                                           include_pixel=False)
        F = peak_pixel_fraction(tw, th, opt.ifov, radial, smear_rad=cfg.optics.los_rate_urad_s * 1e-6 * t,
                                active_width=np.sqrt(cfg.detector.fill_factor), phase_mode=cfg.processing.phase_mode,
                                exp_smear_rad=exp_smear_rad(cfg))
        nfr = cfg.processing.frames_integrated
        N_scene = rate(path.bg_tau * Lb_s) * t
        N_path = rate(path.bg_L_path) * t
        N_opt = det.self_emission_rate() * t
        N_dark = det.dark_rate * t
        dN_vac = F * (rate(Lt) - rate(Lb_s)) * t
        dN = F * (rate(tau * Lt + Lp) - rb) * t
        Nb, Nt = rb * t, rate(tau * Lt + Lp) * t
        nb = det.noise(Nb + F * (Nt - Nb), t, nfr)
        budget = dict(
            t_int_ms=t * 1e3, frames=nfr, peak_pixel_fraction=F,
            charge=dict(scene_background=N_scene, path_radiance=N_path, optics_emission=N_opt, dark=N_dark,
                        total=N_scene + N_path + N_opt + N_dark, full_well=cfg.detector.full_well_e),
            contrast=dict(no_atmosphere=dN_vac, atmospheric_loss=dN_vac - dN, at_aperture=dN),
            noise=dict(shot=nb.shot, dark_shot=nb.dark_shot, read=nb.read, quantisation=nb.quant, fpn=nb.fpn,
                       total=nb.total),
            snr=dN / nb.total)
    img, mean, field, info = render_image(cfg, thermal, atmos, R_km, seed, det, opt)
    return dict(range_km=float(R_km), valid=True, depression_deg=dep, spectra=spectra, budget=budget,
                geometry=view_geometry(cfg, R_km, dep, opt.ifov),
                mtf=_mtf_budget(cfg, opt, lam_s, lam_w, np.array(r0s), t),
                ensquared=_ensquared_energy(cfg, opt, lam_s, lam_w, np.array(r0s), t),
                image=dict(pixels=img, mean=mean, target_fraction=field, **info))
