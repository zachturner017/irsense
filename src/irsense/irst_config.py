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
    dict(id="scan", label="Scan and search"),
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
                            typical=(0.3, 1.0), help="Grey emissivity; emitted intensity I = ε A B(T) per unit wavenumber. The rest, 1 − ε, reflects sky and sun.")
    plume: bool = ctl(False, group="source", label="Hot-gas plume",
                      help="Add a breath plume of hot gas (CO₂ near 4.3 µm, H₂O near 2.7 µm) beside the grey body.",
                      valid="Illustrative band shapes (plume.py), not fitted to line-by-line data or measurements.")
    plume_temperature_k: float = ctl(1000.0, group="source", label="Plume temperature", unit="K", min=500.0, max=2500.0, step=10,
                                     typical=(800.0, 1500.0), help="Temperature of the hot gas.", when={"source.plume": True},
                                     valid="Illustrative assumption.")
    plume_area_m2: float = ctl(2.0, group="source", label="Plume area", unit="m²", min=0.0, exclusive_min=True, max=1000.0,
                               step=0.1, typical=(0.5, 20.0), help="Projected area of the plume toward the sensor.",
                               when={"source.plume": True}, valid="Illustrative assumption.")
    plume_co2_depth: float = ctl(3.0, group="source", label="Plume CO₂ depth", min=0.0, max=100.0, step=0.1, typical=(0.3, 10.0),
                                 help="Peak optical depth of the plume's 4.3 µm CO₂ band (above about 3 it is a blackbody there).",
                                 when={"source.plume": True}, valid="Illustrative assumption.")
    plume_h2o_depth: float = ctl(1.0, group="source", label="Plume H₂O depth", min=0.0, max=100.0, step=0.1, typical=(0.1, 5.0),
                                 help="Peak optical depth of the plume's 2.7 µm water band.", when={"source.plume": True},
                                 valid="Illustrative assumption.")
    fluctuation: str = ctl("none", group="source", label="Intensity fluctuation", choices=["none", "lognormal"],
                           help=("none: a steady source. lognormal: the source's intensity is multiplied by a log-normal factor of mean 1 "
                                 "(one draw per dwell, independent between scans)."),
                           valid="The spread is an assumption, not measured.")
    fluct_sigma: float = ctl(0.5, group="source", label="Fluctuation spread", min=0.0, max=2.0, step=0.05, typical=(0.1, 1.0),
                             help="Standard deviation of ln(intensity factor) (0.5 is about ±5 dB).", when={"source.fluctuation": "lognormal"},
                             valid="An assumption.")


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


@dataclass
class IrstReadoutCfg:
    mode: str = ctl("off", group="detection", label="Readout limit", choices=["off", "itr", "iwr"],
                    help=("off: the frame rate is free. itr: integrate, then read (frame period at least integration plus readout). "
                          "iwr: integrate while reading the last frame (frame period at least the longer of the two)."),
                    valid="Readout time = rows read x columns / (outputs x pixel clock), with no row or frame overhead: a lower bound.")
    outputs: int = ctl(4, group="detection", label="Readout outputs", min=1, max=64, step=1, typical=(1, 16),
                       help="Parallel outputs the focal plane is read through.")
    pixel_clock_mhz: float = ctl(10.0, group="detection", label="Pixel clock", unit="MHz", min=0.1, max=200.0, step=0.5,
                                 typical=(5.0, 40.0), help="Pixels each output reads per second.")
    window_rows: int = ctl(0, group="detection", label="Window rows", unit="px", min=0, max=16384, step=1, typical=(0, 512),
                           help="Rows read (a window reads faster and narrows the field of view); 0 reads the whole frame.")


@dataclass
class IrstBackgroundCfg:
    kind: str = ctl("auto", group="clutter", label="Background behind the source", choices=["auto", "cloud", "sea"],
                    help=("auto: clear sky when the sensor looks level or up, the ground when it looks down past the source. cloud: a cloud "
                          "layer behind the source (when the sight line reaches it beyond the source). sea: the sea when looking down."),
                    valid="Cloud and sea are simple models, not compared with measurements.")
    cloud_height_m: float = ctl(3000.0, group="clutter", label="Cloud height", unit="m", min=100.0, max=15000.0, step=100,
                                typical=(500.0, 10000.0), help="Height of the cloud layer; its temperature is the air temperature there.",
                                when={"background.kind": "cloud"})
    cloud_optical_depth: float = ctl(5.0, group="clutter", label="Cloud visible optical depth", min=0.0, max=100.0, step=0.5,
                                     typical=(0.5, 30.0), help="Visible optical depth of the cloud (finite: thin cloud passes the sky behind it).",
                                     when={"background.kind": "cloud"})
    cloud_ir_ratio: float = ctl(0.5, group="clutter", label="IR / visible optical depth", min=0.0, max=2.0, step=0.05,
                                typical=(0.3, 1.0), help="Infrared absorption optical depth as a fraction of the visible one; emissivity = 1 - exp(-ratio x depth).",
                                when={"background.kind": "cloud"}, valid="A rule-of-thumb ratio taken as an assumption, not verified here.")
    cloud_sunlit: bool = ctl(True, group="clutter", label="Cloud sunlit", help="Sunlit: scattered sun and sky reflect off the cloud; shaded: sky only.",
                             when={"background.kind": "cloud"})
    cloud_reflectance: float = ctl(0.1, group="clutter", label="Cloud reflectance in band", min=0.0, max=1.0, step=0.01, typical=(0.02, 0.6),
                                   help="Constant diffuse reflectance of the cloud across the band (high in SWIR, low in MWIR and LWIR).",
                                   when={"background.kind": "cloud"}, valid="An assumption: real cloud reflectance varies with wavelength and droplet size.")
    cloud_edge_density: float = ctl(0.1, group="clutter", label="Cloud edge density", min=0.0, max=1.0, step=0.01, typical=(0.0, 0.5),
                                    help=("Fraction of the local window that is cloud against clear sky (0 = uniform). Clutter rms from edges = "
                                          "|L_cloud - L_clear| sqrt(p (1 - p)), then filtered like other clutter."),
                                    when={"background.kind": "cloud"}, valid="An assumption: a two-level (cloud / clear) mixture.")
    sea_temperature_k: float = ctl(288.0, group="clutter", label="Sea temperature", unit="K", min=250.0, max=310.0, step=0.5,
                                   typical=(273.0, 305.0), help="Sea-surface temperature.", when={"background.kind": "sea"})
    sea_wind_ms: float = ctl(5.0, group="clutter", label="Sea wind", unit="m/s", min=0.0, max=25.0, step=0.5, typical=(0.0, 15.0),
                             help="Wind speed; sets the wave-slope spread of the Cox-Munk sun glint, sigma^2 = 0.003 + 0.00512 W.",
                             when={"background.kind": "sea"}, valid="Isotropic Cox-Munk slope distribution; no whitecaps, swell or shadowing.")
    sea_glint: bool = ctl(True, group="clutter", label="Include sun glint", help="Add the Cox-Munk glint of the sun on the sea.",
                          when={"background.kind": "sea"})


@dataclass
class IrstScanCfg:
    mode: str = ctl("staring", group="scan", label="Search mode", choices=["staring", "step_stare", "panoramic"],
                    help=("staring: one fixed field of view. step_stare: stop at each field-of-view tile of the field of regard, dwell, step. "
                          "panoramic: sweep the azimuth continuously, bar by bar."))
    for_az_deg: float = ctl(360.0, group="scan", label="Field of regard, azimuth", unit="deg", min=0.1, max=360.0, step=1, typical=(10.0, 360.0),
                            help="Azimuth extent searched, centred on the look azimuth.", when={"scan.mode": ["step_stare", "panoramic"]})
    for_el_deg: float = ctl(10.0, group="scan", label="Field of regard, elevation", unit="deg", min=0.1, max=90.0, step=0.5, typical=(1.0, 40.0),
                            help="Elevation extent searched.", when={"scan.mode": ["step_stare", "panoramic"]})
    el_center_deg: float = ctl(0.0, group="scan", label="Elevation of the centre", unit="deg", min=-90.0, max=90.0, step=0.5, typical=(-20.0, 20.0),
                               help="Elevation of the field of view or field of regard centre (used for the sun-exclusion check).")
    overlap_fraction: float = ctl(0.1, group="scan", label="Tile overlap", min=0.0, max=0.5, step=0.01, typical=(0.0, 0.3),
                                  help="Overlap of neighbouring fields of view.", when={"scan.mode": ["step_stare", "panoramic"]})
    scan_rate_deg_s: float = ctl(30.0, group="scan", label="Scan rate", unit="deg/s", min=0.1, max=720.0, step=1, typical=(5.0, 180.0), log=True,
                                 help="Azimuth sweep rate. A point source stays in the field of view for FOV / rate seconds.", when={"scan.mode": "panoramic"})
    step_settle_s: float = ctl(0.05, group="scan", label="Step and settle time", unit="s", min=0.0, max=5.0, step=0.01, typical=(0.0, 0.5),
                               help="Time to move to and settle on the next tile.", when={"scan.mode": "step_stare"})
    smear_limit_px: float = ctl(0.5, group="scan", label="Smear limit", unit="px", min=0.01, max=10.0, step=0.05, typical=(0.1, 2.0),
                                help="Largest image motion allowed during one integration; it caps the integration time when scanning.",
                                when={"scan.mode": "panoramic"})
    sun_exclusion_deg: float = ctl(20.0, group="scan", label="Sun exclusion angle", unit="deg", min=0.0, max=90.0, step=1, typical=(5.0, 45.0),
                                   help="Warn when the sun is closer than this to the field of view or regard.")
    cumulative_scans: int = ctl(3, group="scan", label="Scans for cumulative Pd", min=1, max=100, step=1, typical=(1, 10),
                                help="Number of scans over which cumulative Pd is reported (independent scans; the target is assumed not to move).")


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
    background: IrstBackgroundCfg = ctl(group="clutter", help="Background.", factory=IrstBackgroundCfg)
    scan: IrstScanCfg = ctl(group="scan", help="Scan and search.", factory=IrstScanCfg)
    readout: IrstReadoutCfg = ctl(group="detection", help="Readout (off by default).", factory=IrstReadoutCfg)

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
        _require(de.kind in ("photon", "thermal"), "detector.kind must be photon or thermal")
        # An uncooled (thermal) crystal is a microbolometer, made for the Far Glow window (Wyrmsight Chapter 4, E4).
        _require(de.kind == "photon" or (b.lambda_min_um >= 7.0 and b.lambda_max_um <= 14.0),
                 "a thermal (uncooled) detector needs a long-wave band inside 7-14 um")
        _require(de.integration_time_ms == "auto" or float(de.integration_time_ms) > 0, "integration_time_ms invalid")
        _require(de.qe_cut_on_um < de.qe_cut_off_um, "detector.qe_cut_on_um must be below qe_cut_off_um")
        _require(self.scan.mode in ("staring", "step_stare", "panoramic"), "scan.mode invalid")
        _require(self.background.kind in ("auto", "cloud", "sea"), "background.kind invalid")
        _require(self.source.fluctuation in ("none", "lognormal"), "source.fluctuation invalid")
        _require(dt.confirm_m <= dt.confirm_n, "confirm_m must not exceed confirm_n")
        ro = self.readout
        _require(ro.mode in ("off", "itr", "iwr"), "readout.mode must be off, itr or iwr")
        _require(0 <= int(ro.window_rows) <= int(de.format_px[1]), "readout.window_rows must be 0 or at most the format's rows")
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
