"""Typed, validated configuration (YAML in, dataclasses out).

Every physical input of the model lives here with units in the field name.
Unknown keys are rejected so typos fail loudly instead of silently using defaults.
"""
from __future__ import annotations

import copy
import dataclasses as dc
import typing
from dataclasses import dataclass, field
from pathlib import Path

import yaml

MODELS = ("tropical", "midlatitude_summer", "midlatitude_winter", "subarctic_summer",
          "subarctic_winter", "us_standard_1976")


@dataclass
class BandCfg:
    name: str = "MWIR"
    lambda_min_um: float = 3.4          # cold-filter cut-on
    lambda_max_um: float = 5.0          # cold-filter cut-off
    edge_width_um: float = 0.05         # 10-90 % filter edge width


@dataclass
class RangeCfg:
    start_km: float = 3.5
    stop_km: float = 30.0
    num: int = 28
    log: bool = True


@dataclass
class PlatformCfg:
    altitude_agl_m: float = 3000.0
    ground_elevation_m: float = 0.0
    mode: str = "fixed_altitude"        # fixed_altitude | fixed_depression
    depression_deg: float = 10.0        # used by fixed_depression
    los_azimuth_deg: float = 0.0        # line-of-sight azimuth from north (for solar path scatter)
    ranges: RangeCfg = field(default_factory=RangeCfg)


@dataclass
class AtmosphereCfg:
    model: str = "midlatitude_summer"
    air_temp_c: float = 20.0            # daily-mean 2 m air temperature
    air_temp_swing_k: float = 10.0      # diurnal peak-to-peak
    rh_pct: float = 50.0                # RH at the mean temperature
    pressure_hpa: float | None = None   # None -> ISA at ground elevation
    wind_ms: float = 3.0
    visibility_km: float = 23.0
    aerosol_scale_height_m: float = 1200.0
    rain_rate_mm_hr: float = 0.0
    rain_top_m: float = 2000.0
    fog_visibility_km: float | None = None
    fog_depth_m: float = 100.0
    cloud_cover: float = 0.0            # 0..1 (sky radiance, solar, SEB)
    cloud_base_m: float = 2000.0
    cloud_layers: list = field(default_factory=list)   # [{base_m, top_m, ext_km1}] in the line of sight
    wet_surface: bool = False
    bl_height_m: float = 3000.0         # height over which surface overrides taper out
    cn2_surface: float = 1.0e-14        # Cn^2 at 2 m [m^-2/3]
    solar_path_scatter: bool = True


@dataclass
class SiteCfg:
    lat_deg: float = 33.0
    day_of_year: int = 180
    local_hour: float = 14.0


@dataclass
class TargetCfg:
    material: str = "vehicle_paint"
    length_m: float = 6.0
    width_m: float = 2.5
    height_m: float = 2.5
    temperature_mode: str = "thermal"   # thermal | delta_t | absolute
    delta_t_k: float = 5.0              # delta_t mode: target minus background
    temperature_c: float = 40.0         # absolute mode
    skin_heat_capacity_j_m2k: float = 1.2e4
    internal_heat_w_m2: float = 0.0


@dataclass
class SceneCfg:
    background: str = "grass"
    target: TargetCfg = field(default_factory=TargetCfg)
    materials: dict = field(default_factory=dict)     # custom: {name: {csv, albedo, k, rho_c, beta, z0, specular}}


@dataclass
class OpticsCfg:
    aperture_diameter_m: float = 0.10
    focal_length_m: float = 0.30
    transmission: float = 0.85
    obscuration_ratio: float = 0.0       # central obscuration diameter / aperture diameter
    wfe_rms_waves_at_band_center: float = 0.07
    jitter_urad_rms: float = 5.0         # per axis
    los_rate_urad_s: float = 0.0         # residual smear rate
    optics_temp_k: float = 293.0
    emissivity_total: float = 0.10       # sum of warm-surface emissivities seen by the detector
    cold_shield_efficiency: float = 1.0
    housing_temp_k: float = 300.0


@dataclass
class DetectorCfg:
    kind: str = "photon"                 # photon | thermal
    pitch_um: float = 15.0
    format_px: list = field(default_factory=lambda: [640, 512])
    fill_factor: float = 0.9
    qe_peak: float = 0.75
    qe_cut_on_um: float = 1.0
    qe_cut_off_um: float = 5.3           # detector cut-off (T2SL/InSb/MCT ~5.3)
    qe_edge_um: float = 0.08
    dark_current_e_s: float = 2.0e4
    read_noise_e: float = 40.0
    full_well_e: float = 1.0e7
    adc_bits: int = 14
    integration_time_ms: float | str = 3.0   # number [ms] or "auto"
    auto_fill_fraction: float = 0.5
    max_integration_ms: float = 10.0
    fpn_fraction: float = 2.0e-4         # residual non-uniformity after 2-pt NUC (of scene+optics signal)
    # thermal (bolometer / microbolometer) detector model
    netd_mk_f1: float = 50.0             # NETD at F/1, 300 K, tau_opt = 1, [mK]
    thermal_time_constant_ms: float = 10.0


@dataclass
class ProcessingCfg:
    frames_integrated: int = 1
    pfa_per_pixel: float = 1.0e-6
    ttp_enabled: bool = True
    task_v50: float = 3.0                # TTP V50 [cycles] for the chosen task (set per program!)
    ttp_snr_threshold: float = 2.5       # SNR needed for the observer to resolve a modulation
    ttp_xi_max_cyc_mrad: float | None = None
    phase_mode: str = "mean"             # mean | worst | best : target/pixel sample phase
    detect_polarity: str = "both"        # both (|contrast|, two-sided threshold) | hot | cold


@dataclass
class Config:
    name: str = "unnamed"
    band: BandCfg = field(default_factory=BandCfg)
    platform: PlatformCfg = field(default_factory=PlatformCfg)
    atmosphere: AtmosphereCfg = field(default_factory=AtmosphereCfg)
    site: SiteCfg = field(default_factory=SiteCfg)
    scene: SceneCfg = field(default_factory=SceneCfg)
    optics: OpticsCfg = field(default_factory=OpticsCfg)
    detector: DetectorCfg = field(default_factory=DetectorCfg)
    processing: ProcessingCfg = field(default_factory=ProcessingCfg)
    scenarios: list = field(default_factory=list)      # [{name, <section>: {overrides}}]

    # ------------------------------------------------------------------ construction
    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        cfg = _build(cls, d or {})
        cfg.validate()
        return cfg

    @classmethod
    def from_yaml(cls, path: str | Path) -> "Config":
        with open(path) as f:
            return cls.from_dict(yaml.safe_load(f))

    def to_dict(self) -> dict:
        return dc.asdict(self)

    def with_overrides(self, overrides: dict) -> "Config":
        d = copy.deepcopy(self.to_dict())
        _deep_update(d, overrides)
        d["scenarios"] = []
        return Config.from_dict(d)

    # ------------------------------------------------------------------ validation
    def validate(self) -> None:
        b, p, a, o, de, s = self.band, self.platform, self.atmosphere, self.optics, self.detector, self.scene
        _require(0.5 <= b.lambda_min_um < b.lambda_max_um <= 14.0, "band wavelengths must satisfy 0.5 <= min < max <= 14 um")
        _require(1.9 <= b.lambda_min_um, "model supports 2.0-14 um (LOWTRAN-trained band model)")
        _require(a.model in MODELS, f"atmosphere.model must be one of {MODELS}")
        _require(0 <= a.rh_pct <= 100, "rh_pct must be 0..100")
        _require(a.visibility_km > 0.05, "visibility_km must be > 0.05")
        _require(0 <= a.cloud_cover <= 1, "cloud_cover must be 0..1")
        _require(a.rain_rate_mm_hr >= 0, "rain rate must be >= 0")
        _require(p.mode in ("fixed_altitude", "fixed_depression"), "platform.mode invalid")
        _require(p.altitude_agl_m > 0, "altitude must be > 0")
        _require(0 < p.depression_deg <= 90, "depression_deg must be in (0, 90]")
        _require(0 < p.ranges.start_km < p.ranges.stop_km and p.ranges.num >= 2, "range sweep invalid")
        _require(o.aperture_diameter_m > 0 and o.focal_length_m > 0, "optics geometry must be positive")
        _require(0 <= o.obscuration_ratio < 0.8, "obscuration_ratio must be in [0, 0.8)")
        _require(0 < o.transmission <= 1, "optics transmission must be in (0, 1]")
        _require(de.kind in ("photon", "thermal"), "detector.kind must be photon|thermal")
        _require(0 < de.fill_factor <= 1 and 0 < de.qe_peak <= 1, "fill_factor / qe_peak must be in (0, 1]")
        _require(de.integration_time_ms == "auto" or float(de.integration_time_ms) > 0, "integration_time_ms invalid")
        _require(self.processing.phase_mode in ("mean", "worst", "best"), "processing.phase_mode invalid")
        _require(self.processing.detect_polarity in ("both", "hot", "cold"), "processing.detect_polarity invalid")
        _require(0 < self.processing.pfa_per_pixel < 0.5, "pfa_per_pixel must be in (0, 0.5)")
        _require(self.scene.target.temperature_mode in ("thermal", "delta_t", "absolute"), "target.temperature_mode invalid")
        _require(self.processing.frames_integrated >= 1, "frames_integrated >= 1")
        if a.fog_visibility_km is not None:
            _require(a.fog_visibility_km > 0.01, "fog_visibility_km must be > 0.01")


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ValueError(f"invalid configuration: {msg}")


def _deep_update(base: dict, upd: dict) -> None:
    for k, v in upd.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_update(base[k], v)
        else:
            base[k] = v


def _build(cls, data: dict):
    hints = typing.get_type_hints(cls)
    names = {f.name for f in dc.fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ValueError(f"unknown key(s) {sorted(unknown)} in section '{cls.__name__}'; valid keys: {sorted(names)}")
    kwargs = {}
    for k, v in data.items():
        t = hints[k]
        if dc.is_dataclass(t) and isinstance(v, dict):
            v = _build(t, v)
        elif isinstance(v, str) and (t is float or float in typing.get_args(t)):
            try:                      # PyYAML parses "1.0e7" (no sign in exponent) as a string
                v = float(v)
            except ValueError:
                pass
        kwargs[k] = v
    return cls(**kwargs)
