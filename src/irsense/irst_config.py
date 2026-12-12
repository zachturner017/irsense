"""Configuration and control schema of the IRST (point-source search) page.

A second use case next to the imager: a small source seen against sky or ground, searched over many frames at a
stated false-alarm rate.  It has its own configuration so nothing on the imager page depends on it.  The sections
both pages use (band, atmosphere, site, optics, detector) reuse the imager dataclasses - one definition, one set of
limits - and :func:`irst_control_schema` offers only the keys that matter here.  The source is generic: a grey
body with a temperature, an area and an emissivity.
"""
from __future__ import annotations

import copy
import dataclasses as dc
from dataclasses import dataclass

from .config import (AtmosphereCfg, BandCfg, DetectorCfg, OpticsCfg, SCHEMA_VERSION, SiteCfg, _build, _check_field,
                     _deep_update, _require, _type_name, _walk, ctl)

IRST_GROUPS = [
    dict(id="geometry", label="Geometry"),
    dict(id="source", label="Point source"),
    dict(id="sensor", label="Sensor"),
    dict(id="atmosphere", label="Atmosphere"),
    dict(id="site", label="Site and time"),
    dict(id="clutter", label="Background and clutter"),
    dict(id="detection", label="Detection"),
    dict(id="meta", label="Run"),
]


@dataclass
class IrstGeometryCfg:
    sensor_altitude_m: float = ctl(8000.0, group="geometry", label="Sensor altitude", unit="m", min=0.0, exclusive_min=True,
                                   max=20000.0, step=100, typical=(100.0, 15000.0), help="Height of the sensor above the ground.",
                                   valid="Band model fitted for sensor altitudes 0-12 km (docs/VALIDATION.md).")
    source_altitude_m: float = ctl(8000.0, group="geometry", label="Source altitude", unit="m", min=0.0, max=30000.0,
                                   step=100, typical=(0.0, 20000.0),
                                   help="Height of the source above the ground. Sets what lies behind it: sky when the sensor looks level or up, ground when it looks down past it.")
    los_azimuth_deg: float = ctl(0.0, group="geometry", label="Look azimuth", unit="deg", min=0.0, max=360.0, step=1,
                                 typical=(0.0, 360.0), help="Line-of-sight azimuth from north; sets the angle to the sun.")
    range_start_km: float = ctl(10.0, group="geometry", label="Range start", unit="km", min=0.0, exclusive_min=True,
                                max=300.0, step=1, typical=(1.0, 50.0), log=True, help="Shortest slant range of the sweep.")
    range_stop_km: float = ctl(200.0, group="geometry", label="Range stop", unit="km", min=0.0, exclusive_min=True,
                               max=300.0, step=5, typical=(50.0, 300.0), log=True, help="Longest slant range of the sweep.",
                               valid="Band-model validation covers horizontal paths only to the length in docs/VALIDATION.md; longer paths are extrapolated.")
    range_num: int = ctl(36, group="geometry", label="Range points", min=2, max=120, step=1, typical=(12, 80),
                         help="Number of ranges in the sweep (log spaced).")


@dataclass
class IrstSourceCfg:
    temperature_k: float = ctl(320.0, group="source", label="Source temperature", unit="K", min=200.0, max=3000.0, step=5,
                               typical=(250.0, 1500.0), help="Absolute temperature of the grey-body source.",
                               valid="Illustrative assumption, not measured data.")
    area_m2: float = ctl(0.1, group="source", label="Radiating area", unit="m²", min=0.0, exclusive_min=True, max=1000.0,
                         step=0.1, typical=(0.1, 50.0), help="Projected area of the source toward the sensor.",
                         valid="Illustrative assumption, not measured data.")
    emissivity: float = ctl(0.8, group="source", label="Emissivity", min=0.0, exclusive_min=True, max=1.0, step=0.01,
                            typical=(0.3, 1.0), help="Grey emissivity; intensity I = ε A B(T) per unit wavenumber.")


@dataclass
class IrstClutterCfg:
    clutter_rms_fraction: float = ctl(0.01, group="clutter", label="Clutter rms", min=0.0, max=1.0, step=0.005,
                                      typical=(0.0, 0.1),
                                      help="Fine-scale rms of the background radiance as a fraction of the background. 0 = noise-limited.",
                                      valid="An assumption: no sky or cloud statistics were measured or compared.")
    clutter_corr_mrad: float = ctl(2.0, group="clutter", label="Clutter correlation angle", unit="mrad", min=0.0,
                                   exclusive_min=True, max=1000.0, step=0.1, typical=(0.2, 50.0), log=True,
                                   help="Angular correlation length of the background structure (fixed in angle).",
                                   valid="An assumption.")
    clutter_exponent: float = ctl(3.0, group="clutter", label="Clutter spectral exponent", min=2.0, exclusive_min=True,
                                  max=6.0, step=0.1, typical=(2.5, 4.0),
                                  help="Power-law slope p of the clutter spectrum, S(f) ∝ (1 + (2π f θc)²)^(-p/2); p > 2.",
                                  valid="An assumption.")
    clutter_window_px: float = ctl(9.0, group="clutter", label="Local-mean window", unit="px", min=3.0, max=101.0, step=2,
                                   typical=(5.0, 21.0), help="Width of the local-mean (background) subtraction in pixels.")


@dataclass
class IrstDetectionCfg:
    false_alarms_per_hour: float = ctl(1.0, group="detection", label="False alarms allowed", unit="/ hour", min=0.0,
                                       exclusive_min=True, max=1e6, step=0.1, typical=(0.01, 1000.0), log=True,
                                       help="Allowed false alarms per hour from the whole focal plane after confirmation; the per-look Pfa is solved from it.",
                                       valid="Gaussian noise tail assumed; real sensors have heavier tails, so Pd is optimistic.")
    frame_rate_hz: float = ctl(100.0, group="detection", label="Frame rate", unit="Hz", min=0.1, max=10000.0, step=1,
                               typical=(10.0, 400.0), log=True, help="Detector frames per second.")
    frames_integrated: int = ctl(1, group="detection", label="Frames per look", min=1, max=1000, step=1, typical=(1, 32),
                                 help="Frames averaged into one decision (noise falls as 1/√N; clutter and fixed pattern do not).")
    confirm_m: int = ctl(2, group="detection", label="Confirm M", min=1, max=20, step=1, typical=(1, 5),
                         help="Detections needed within the window (M of N).")
    confirm_n: int = ctl(3, group="detection", label="Window N", min=1, max=20, step=1, typical=(1, 8),
                         help="Looks in the confirmation window (M of N); the same pixel must fire.")
    phase_mode: str = ctl("mean", group="detection", label="Pixel phase", choices=["mean", "worst", "best"],
                          help="Where the source falls on the pixel: averaged over phases, worst, or best.")


def _optics_default() -> OpticsCfg:
    return OpticsCfg(aperture_diameter_m=0.15, focal_length_m=0.30)


def _detector_default() -> DetectorCfg:
    return DetectorCfg(integration_time_ms="auto")


@dataclass
class IrstConfig:
    name: str = ctl("irst", group="meta", label="Name", help="Name of the configuration.")
    band: BandCfg = ctl(group="sensor", help="Spectral band.", factory=BandCfg)
    geometry: IrstGeometryCfg = ctl(group="geometry", help="Geometry.", factory=IrstGeometryCfg)
    source: IrstSourceCfg = ctl(group="source", help="Point source.", factory=IrstSourceCfg)
    atmosphere: AtmosphereCfg = ctl(group="atmosphere", help="Atmosphere.", factory=AtmosphereCfg)
    site: SiteCfg = ctl(group="site", help="Site and time.", factory=SiteCfg)
    optics: OpticsCfg = ctl(group="sensor", help="Optics.", factory=_optics_default)
    detector: DetectorCfg = ctl(group="sensor", help="Detector.", factory=_detector_default)
    clutter: IrstClutterCfg = ctl(group="clutter", help="Clutter.", factory=IrstClutterCfg)
    detection: IrstDetectionCfg = ctl(group="detection", help="Detection.", factory=IrstDetectionCfg)

    @classmethod
    def from_dict(cls, d: dict) -> "IrstConfig":
        cfg = _build(cls, d or {}, "")
        cfg.validate()
        return cfg

    def to_dict(self) -> dict:
        return dc.asdict(self)

    def with_overrides(self, overrides: dict) -> "IrstConfig":
        d = copy.deepcopy(self.to_dict())
        _deep_update(d, overrides)
        return IrstConfig.from_dict(d)

    def validate(self) -> None:
        for path, f, value, _cls in _walk(self):
            _check_field(path, f.metadata.get("ctl"), f.type, value, self)
        b, g, de, dt = self.band, self.geometry, self.detector, self.detection
        _require(0.9 <= b.lambda_min_um < b.lambda_max_um <= 14.0, "band wavelengths must satisfy 0.9 <= min < max <= 14 um")
        _require(g.range_start_km < g.range_stop_km, "range_start_km must be below range_stop_km")
        _require(de.kind == "photon", "the IRST page models photon detectors only")
        _require(de.integration_time_ms == "auto" or float(de.integration_time_ms) > 0, "integration_time_ms invalid")
        _require(de.qe_cut_on_um < de.qe_cut_off_um, "detector.qe_cut_on_um must be below qe_cut_off_um")
        _require(dt.confirm_m <= dt.confirm_n, "confirm_m must not exceed confirm_n")
        _require(self.atmosphere.model in ("tropical", "midlatitude_summer", "midlatitude_winter", "subarctic_summer",
                                           "subarctic_winter", "us_standard_1976"), "atmosphere.model invalid")


# Shared keys the IRST page does not offer (thermal-detector settings, ground-surface weather).
_HIDDEN = {"detector.kind", "detector.netd_mk_f1", "detector.thermal_time_constant_ms",
           "atmosphere.air_temp_swing_k", "atmosphere.wind_ms", "atmosphere.wet_surface", "atmosphere.bl_height_m",
           "atmosphere.cloud_cover", "atmosphere.cloud_base_m"}


def irst_control_schema() -> dict:
    controls = []
    for path, f, value, _cls in _walk(IrstConfig()):
        md = dict(f.metadata.get("ctl") or {})
        if not md or path in _HIDDEN:
            continue
        when = md.get("when")
        if when and "detector.kind" in when:
            if when["detector.kind"] != "photon":
                continue
            md["when"] = None
        tname, nullable = _type_name(f.type, path) if path != "detector.format_px" else ("int_pair", False)
        choices = md.pop("choices")
        if tname == "string" and choices is not None:
            tname = "enum"
        item = md.pop("item_schema")
        entry = dict(key=path, type=tname, nullable=nullable, default=copy.deepcopy(value),
                     section=path.split(".")[0], label=md.pop("label") or path.rsplit(".", 1)[-1], **md)
        if choices is not None:
            entry["choices"] = list(choices)
        if item is not None:
            entry["item_schema"] = item
        controls.append(entry)
    return dict(version=SCHEMA_VERSION, groups=IRST_GROUPS, controls=controls)
