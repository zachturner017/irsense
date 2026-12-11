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
from .cache import StageCache, stable_hash
from .config import Config
from .detector import Detector
from .optics import Optics
from .radiometry import SpectralGrid, dL_dT_band, earth_sun_factor, make_grid, planck_photon_nu, solar_exo_irradiance_nu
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
    lo = max(710.0, 1e4 / (b.lambda_max_um + 0.4))
    hi = min(5010.0, 1e4 / (b.lambda_min_um - 0.3))
    return float(np.floor(lo / 5) * 5), float(np.ceil(hi / 5) * 5)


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
                        "grid": grid_bounds(cfg)})


def _compute_atmos(cfg: Config, key: str) -> AtmosState:
    a, site = cfg.atmosphere, cfg.site
    grid = make_grid(*grid_bounds(cfg), 5.0)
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
    diffus_el = 36.87                                          # secant 5/3 diffusivity
    L_clear = pp.sky_radiance(profile, clear, grid, diffus_el)
    cl = None
    if Cc > 0:
        cl = pp.Hydrometeors(**{**clear.__dict__, "cloud_layers": [pp.CloudLayer(
            a.cloud_base_m / 1000, a.cloud_base_m / 1000 + 0.5)]})
        L_over = pp.sky_radiance(profile, cl, grid, diffus_el)
    else:
        L_over = L_clear
    E_sky = np.pi * ((1 - Cc) * L_clear + Cc * L_over)
    rows = []
    for e in SKY_ELEV_TABLE:
        Lc = pp.sky_radiance(profile, clear, grid, e)
        Lo = pp.sky_radiance(profile, cl, grid, e) if Cc > 0 else Lc
        rows.append((1 - Cc) * Lc + Cc * Lo)
    sky_table = np.array(rows)
    if el > 1.0:
        T_sun = pp.slant_transmittance_to_space(profile, clear, grid, el)
        E0 = solar_exo_irradiance_nu(grid.nu, earth_sun_factor(site.day_of_year))
        E_sun_norm = E0 * T_sun * sc.cloud_solar_factor(Cc)
        E_sun_horiz = E_sun_norm * np.sin(np.radians(el))
    else:
        E_sun_norm = np.zeros_like(grid.nu); E_sun_horiz = np.zeros_like(grid.nu)
    return AtmosState(key, grid, weather, p0, hour, T_air, profile, hydro, el, az, E_sky, sky_table,
                      E_sun_norm, E_sun_horiz)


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


def path_geometry(cfg: Config, R_km: float) -> tuple[atm.PathGeometry, float]:
    """Line of sight from the sensor to the aim point (target mid-height) at slant range ``R_km``."""
    p = cfg.platform
    h_s = p.altitude_agl_m / 1000.0
    h_t = 0.5 * cfg.scene.target.height_m / 1000.0
    dep = float(atm.depression_for_range(h_s, h_t, R_km)) if p.mode == "fixed_altitude" else p.depression_deg
    return atm.make_path(h_s, dep, R_km), dep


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
                h_t=cfg.scene.target.height_m, az=p.los_azimuth_deg, cn2=cfg.atmosphere.cn2_surface)


def _compute_path(cfg: Config, atmos: AtmosState, R: float) -> PathEntry:
    p = cfg.platform
    if p.mode == "fixed_altitude" and R < p.altitude_agl_m / 1000.0 - 1e-6:
        return PathEntry(R, False)
    geom, dep = path_geometry(cfg, R)
    sun = atmos.sun_el > 1
    ps = pp.integrate_path(atmos.profile, atmos.hydro, geom, atmos.grid,
                           E_sun_nu=atmos.E_sun_norm if sun else None,
                           cos_theta_scatter=scatter_cos(cfg, atmos, dep) if sun else None)
    I = pp.turbulence_path_integral(geom, cfg.atmosphere.cn2_surface, atmos.sun_el < 0)
    return PathEntry(R, True, dep, ps.tau_total[-1].copy(), ps.L_path[-1].copy(), I)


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
               "well_fill", "snr_full"]


RESULT_UNITS = {
    "tau_band": "", "Lpath_band": "W m⁻² sr⁻¹ (cm⁻¹)⁻¹", "dL_app": "W m⁻² sr⁻¹ (cm⁻¹)⁻¹", "dT_app_K": "K", "frac": "",
    "t_int_ms": "ms", "N_t": "e⁻", "N_b": "e⁻", "dN": "e⁻", "sigma": "e⁻", "snr": "", "pd": "", "resp_e_K": "e⁻/K",
    "resp_dl_K": "DN/K", "sigma_shot": "e⁻", "sigma_dark": "e⁻", "sigma_read": "e⁻", "sigma_quant": "e⁻",
    "sigma_fpn": "e⁻", "ttp_n": "cycles", "ttp_p": "", "depression_deg": "deg", "ifov_footprint_m": "m",
    "pix_on_target": "px", "r0_m": "m", "well_fill": "", "snr_full": "",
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


def target_geometry(cfg: Config, dep_deg, R_km):
    """Projected target angular width, height [rad] and area [m^2] seen at depression ``dep_deg``."""
    t = cfg.scene.target
    d = np.radians(dep_deg)
    w = t.width_m / (R_km * 1e3)
    h = (t.length_m * np.sin(d) + t.height_m * np.cos(d)) / (R_km * 1e3)
    return w, h, w * h * (R_km * 1e3) ** 2


def sensor_stage(cfg: Config, thermal: ThermalState, atmos: AtmosState, paths: list[PathEntry],
                 det: Detector | None = None, opt: Optics | None = None, cancel=None):
    g = atmos.grid
    opt = opt or Optics(cfg.optics, cfg.detector.pitch_um)
    det = det or Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    lam_s, lam_w = effective_wavelengths(g, det)
    T_bg, T_tg = thermal.temperatures(cfg, atmos.hour)
    ranges = np.array([p.range_km for p in paths], float)
    out = {k: np.full(ranges.size, np.nan) for k in RESULT_KEYS}
    kpfa = detection_threshold(cfg)
    is_thermal = cfg.detector.kind == "thermal"
    night = atmos.sun_el < 0
    fom = sensor_figures_of_merit(cfg, det, opt)
    idx = np.array([i for i, p in enumerate(paths) if p.valid], int)
    meta = dict(T_bg_K=T_bg, T_tg_K=T_tg, sun_el=atmos.sun_el, sun_az=atmos.sun_az, hour=atmos.hour,
                T_air_K=atmos.T_air, band=cfg.band.name, thermal_kind=cfg.detector.kind)
    if idx.size == 0:
        return out, fom, meta
    R = ranges[idx]
    dep = np.array([paths[i].depression_deg for i in idx])
    tau = np.stack([paths[i].tau for i in idx])
    Lp = np.stack([paths[i].L_path for i in idx])
    turb = [paths[i].turb_integral for i in idx]

    # surface-leaving radiance seen at each range's depression angle
    ills = [atmos.illumination(d) for d in dep]
    Lt = np.stack([sc.surface_leaving_radiance(g, thermal.tg, T_tg, il, d) for il, d in zip(ills, dep)])
    Lb = np.stack([sc.surface_leaving_radiance(g, thermal.bg, T_bg, il, d) for il, d in zip(ills, dep)])
    La_t, La_b = tau * Lt + Lp, tau * Lb + Lp
    band_w = det.S
    dLw = g.integrate(band_w * (La_t - La_b))
    filt_norm = float(g.integrate(band_w))
    out["tau_band"][idx] = g.integrate(band_w * tau * Lb) / np.maximum(g.integrate(band_w * Lb), 1e-30)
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
    if is_thermal:
        nedl = fom["NETD_mK"] * 1e-3 * fom["dL_dT"]            # weighted-radiance noise equivalent
        sigma = nedl / np.sqrt(nfr)
        dN = F * dLw
        snr_full = dLw / sigma
        snr = dN / sigma
        out["sigma"][idx] = sigma; out["dN"][idx] = dN
        out["resp_e_K"][idx] = F * fom["dL_dT"]                 # units: weighted radiance / K
    else:
        rt = det.rate_from_radiance(La_t)
        t = det.integration_time_s(rb)
        out["t_int_ms"][idx] = t * 1e3
        Nb, Nt = rb * t, rt * t
        dN = F * (Nt - Nb)
        nb = det.noise(Nb + F * (Nt - Nb), t, nfr)
        snr = dN / nb.total
        out["N_t"][idx], out["N_b"][idx], out["dN"][idx], out["sigma"][idx] = Nt, Nb, dN, nb.total
        out["sigma_shot"][idx], out["sigma_dark"][idx], out["sigma_read"][idx] = nb.shot, nb.dark_shot, nb.read
        out["sigma_quant"][idx], out["sigma_fpn"][idx] = nb.quant, nb.fpn
        out["well_fill"][idx] = nb.mean_e / cfg.detector.full_well_e
        snr_full = (Nt - Nb) / det.noise(Nt, t, nfr).total
        # end-to-end responsivity: apparent signal change per K of target temperature
        dT = 0.5
        Lt2 = np.stack([sc.surface_leaving_radiance(g, thermal.tg, T_tg + dT, il, d) for il, d in zip(ills, dep)])
        Lt1 = np.stack([sc.surface_leaving_radiance(g, thermal.tg, T_tg - dT, il, d) for il, d in zip(ills, dep)])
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
             det: Detector | None = None, opt: Optics | None = None) -> Results:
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
    data, fom, meta = sensor_stage(cfg, thermal, atmos, paths, det, opt, cancel)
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
