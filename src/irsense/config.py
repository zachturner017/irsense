"""Typed, validated configuration (YAML in, dataclasses out) and the control schema.

Every physical input of the model lives here with units in the field name.  Each field also
carries *control metadata* (unit, hard limits, step, typical range, UI group, one-line help and a
validity note) attached with :func:`ctl`; that metadata is the single source of truth for

* validation (:meth:`Config.validate`: type, hard limits, choices; used by the CLI and the API), and
* the JSON control schema the web UI is generated from (:func:`control_schema`).

Unknown keys are rejected so typos fail loudly instead of silently using defaults.
"""
from __future__ import annotations

import copy
import dataclasses as dc
import math
import typing
from dataclasses import dataclass, field
from pathlib import Path

import yaml

MODELS = ("tropical", "midlatitude_summer", "midlatitude_winter", "subarctic_summer",
          "subarctic_winter", "us_standard_1976")

SCHEMA_VERSION = 1

GROUPS = [
    dict(id="sensor", label="Sensor"),
    dict(id="geometry", label="Platform and geometry"),
    dict(id="atmosphere", label="Atmosphere and weather"),
    dict(id="site", label="Site and time"),
    dict(id="scene", label="Scene"),
    dict(id="detection", label="Detection"),
    dict(id="meta", label="Run"),
]

MATERIAL_CHOICES = "@materials"        # placeholder: resolved to the material names at export / validation


def ctl(default=dc.MISSING, *, group: str, help: str, unit: str = "", min=None, max=None,
        exclusive_min: bool = False, exclusive_max: bool = False, step=None, typical=None,
        valid: str = "", choices=None, log: bool = False, label: str | None = None,
        control: bool = True, factory=None, item_schema=None, when: dict | None = None):
    """A dataclass field with control metadata (see module docstring).

    ``when`` = {key path: value} marks a control that only affects results when another key has that
    value (e.g. photon-detector settings); the UI hides it otherwise.
    """
    md = dict(group=group, help=help, unit=unit, min=min, max=max, exclusive_min=exclusive_min,
              exclusive_max=exclusive_max, step=step, typical=list(typical) if typical else None, valid=valid,
              choices=choices, log=log, label=label, control=control, item_schema=item_schema, when=when)
    if factory is not None:
        return field(default_factory=factory, metadata={"ctl": md})
    return field(default=default, metadata={"ctl": md})


BAND_VALID = "Molecular band model fitted to LBLRTM and validated 0.9-14 um (docs/VALIDATION.md). SWIR solar scattering is single-scatter only."


@dataclass
class BandCfg:
    name: str = ctl("MWIR", group="sensor", label="Band label", help="Name of the band, shown in plots and reports.")
    lambda_min_um: float = ctl(3.4, group="sensor", label="Filter cut-on", unit="µm", min=0.9, max=14.0, step=0.05,
                               typical=(3.0, 8.0), help="Cold-filter cut-on wavelength (50 % point).", valid=BAND_VALID)
    lambda_max_um: float = ctl(5.0, group="sensor", label="Filter cut-off", unit="µm", min=0.9, max=14.0, step=0.05,
                               typical=(4.2, 14.0), help="Cold-filter cut-off wavelength (50 % point).", valid=BAND_VALID)
    edge_width_um: float = ctl(0.05, group="sensor", label="Filter edge width", unit="µm", min=0.0, exclusive_min=True,
                               max=1.0, step=0.01, typical=(0.02, 0.3), help="10-90 % width of each filter edge.")


@dataclass
class RangeCfg:
    start_km: float = ctl(3.5, group="geometry", label="Range start", unit="km", min=0.0, exclusive_min=True, max=300.0,
                          step=0.1, typical=(0.5, 10.0), log=True, help="Shortest slant range of the sweep.",
                          valid="Band model fitted for horizontal paths up to 30 km and ground-intercept slant paths.")
    stop_km: float = ctl(30.0, group="geometry", label="Range stop", unit="km", min=0.0, exclusive_min=True, max=300.0,
                         step=0.5, typical=(5.0, 50.0), log=True, help="Longest slant range of the sweep.",
                         valid="Band model fitted for horizontal paths up to 30 km and ground-intercept slant paths.")
    num: int = ctl(28, group="geometry", label="Range points", min=2, max=400, step=1, typical=(10, 60),
                   help="Number of ranges evaluated (capped at 400).")
    log: bool = ctl(True, group="geometry", label="Log spacing", help="Space ranges logarithmically (else linearly).")


@dataclass
class PlatformCfg:
    altitude_agl_m: float = ctl(3000.0, group="geometry", label="Sensor altitude", unit="m", min=0.0, exclusive_min=True,
                                max=20000.0, step=50, typical=(100.0, 10000.0),
                                help="Sensor height above local ground.",
                                valid="Band model fitted for sensor altitudes 0-12 km.")
    ground_elevation_m: float = ctl(0.0, group="geometry", label="Ground elevation", unit="m", min=-500.0, max=5000.0,
                                    step=50, typical=(0.0, 2000.0),
                                    help="Terrain height above sea level; sets surface pressure when pressure is not given.",
                                    valid="Only the surface pressure (ISA) changes; the reference profile is not shifted.")
    mode: str = ctl("fixed_altitude", group="geometry", label="Geometry mode", choices=["fixed_altitude", "fixed_depression"],
                    help="fixed_altitude: depression follows range; fixed_depression: constant look angle.")
    depression_deg: float = ctl(10.0, group="geometry", label="Depression angle", unit="deg", min=0.0, exclusive_min=True,
                                max=90.0, step=0.5, typical=(2.0, 45.0),
                                help="Look-down angle below horizontal (fixed_depression mode only).", when={"platform.mode": "fixed_depression"})
    los_azimuth_deg: float = ctl(0.0, group="geometry", label="Look azimuth", unit="deg", min=0.0, max=360.0, step=1,
                                 typical=(0.0, 360.0), help="Line-of-sight azimuth from north; sets the solar scattering angle.")
    ranges: RangeCfg = ctl(group="geometry", help="Range sweep.", factory=RangeCfg)


@dataclass
class AtmosphereCfg:
    model: str = ctl("midlatitude_summer", group="atmosphere", label="Reference atmosphere", choices=list(MODELS),
                     help="AFGL reference profile; surface values below override its lowest layers.")
    air_temp_c: float = ctl(20.0, group="atmosphere", label="Air temperature", unit="°C", min=-60.0, max=55.0, step=0.5,
                            typical=(-20.0, 40.0), help="Daily-mean 2 m air temperature.")
    air_temp_swing_k: float = ctl(10.0, group="atmosphere", label="Diurnal swing", unit="K", min=0.0, max=30.0, step=0.5,
                                  typical=(4.0, 15.0), help="Peak-to-peak diurnal air-temperature range (max near 15:00).")
    rh_pct: float = ctl(50.0, group="atmosphere", label="Relative humidity", unit="%", min=0.0, max=100.0, step=1,
                        typical=(20.0, 95.0), help="Relative humidity at the daily-mean temperature.")
    pressure_hpa: float | None = ctl(None, group="atmosphere", label="Surface pressure", unit="hPa", min=500.0, max=1100.0,
                                     step=1, typical=(950.0, 1030.0), help="Surface pressure; empty = ISA at ground elevation.")
    wind_ms: float = ctl(3.0, group="atmosphere", label="Wind speed", unit="m/s", min=0.0, max=40.0, step=0.5,
                         typical=(0.5, 10.0), help="2 m wind speed (drives convective cooling of ground and target).")
    visibility_km: float = ctl(23.0, group="atmosphere", label="Visibility", unit="km", min=0.05, exclusive_min=True,
                               max=300.0, step=0.5, typical=(2.0, 50.0), log=True,
                               help="Meteorological range at 0.55 µm (sets haze extinction).")
    aerosol_scale_height_m: float = ctl(1200.0, group="atmosphere", label="Aerosol scale height", unit="m", min=100.0,
                                        max=10000.0, step=50, typical=(500.0, 3000.0),
                                        help="E-folding height of boundary-layer aerosol.")
    rain_rate_mm_hr: float = ctl(0.0, group="atmosphere", label="Rain rate", unit="mm/h", min=0.0, max=200.0, step=0.5,
                                 typical=(0.0, 25.0), help="Marshall-Palmer rain extinction; any rain also wets the ground.")
    rain_top_m: float = ctl(2000.0, group="atmosphere", label="Rain top", unit="m", min=100.0, max=10000.0, step=100,
                            typical=(1000.0, 4000.0), help="Height of the top of the rain layer.")
    fog_visibility_km: float | None = ctl(None, group="atmosphere", label="Fog visibility", unit="km", min=0.01,
                                          exclusive_min=True, max=10.0, step=0.05, typical=(0.1, 2.0), log=True,
                                          help="Visibility inside a shallow ground fog; empty = no fog.")
    fog_depth_m: float = ctl(100.0, group="atmosphere", label="Fog depth", unit="m", min=1.0, max=2000.0, step=10,
                             typical=(20.0, 300.0), help="Depth of the ground fog layer.")
    cloud_cover: float = ctl(0.0, group="atmosphere", label="Cloud cover", unit="", min=0.0, max=1.0, step=0.05,
                             typical=(0.0, 1.0), help="Sky fraction covered (sky radiance, sunlight, surface energy balance).")
    cloud_base_m: float = ctl(2000.0, group="atmosphere", label="Cloud base", unit="m", min=100.0, max=15000.0, step=100,
                              typical=(300.0, 5000.0), help="Base height of the cloud deck used for sky radiance.")
    cloud_layers: list = ctl(group="atmosphere", label="Cloud layers in line of sight", factory=list,
                             help="Gray cloud slabs crossed by the line of sight.",
                             item_schema=dict(base_m=dict(type="float", unit="m", min=0.0, max=20000.0, required=True),
                                              top_m=dict(type="float", unit="m", min=0.0, max=20000.0, required=True),
                                              ext_km1=dict(type="float", unit="1/km", min=0.0, max=500.0, default=45.0)))
    wet_surface: bool = ctl(False, group="atmosphere", label="Wet surfaces",
                            help="Rain-wetted ground (raises evaporation in the surface energy balance).")
    bl_height_m: float = ctl(3000.0, group="atmosphere", label="Boundary-layer height", unit="m", min=100.0, max=10000.0,
                             step=100, typical=(500.0, 3000.0), help="Height over which surface overrides taper into the profile.")
    cn2_surface: float = ctl(1.0e-14, group="atmosphere", label="Cn² at 2 m", unit="m^-2/3", min=1e-18, max=1e-11, step=None,
                             typical=(1e-16, 1e-13), log=True, help="Refractive-index structure constant near the ground.")
    solar_path_scatter: bool = ctl(True, group="atmosphere", label="Solar path scatter",
                                   help="Include single-scattered sunlight in path radiance.")


@dataclass
class SiteCfg:
    lat_deg: float = ctl(33.0, group="site", label="Latitude", unit="deg", min=-90.0, max=90.0, step=0.5,
                         typical=(-60.0, 70.0), help="Site latitude (north positive).")
    day_of_year: int = ctl(180, group="site", label="Day of year", min=1, max=366, step=1, typical=(1, 365),
                           help="Day of year (1 = 1 January).")
    local_hour: float = ctl(14.0, group="site", label="Local solar time", unit="h", min=0.0, max=24.0, step=0.25,
                            typical=(0.0, 24.0), help="Local solar time; moves the sun and indexes the diurnal temperatures.")
    airglow_scale: float = ctl(1.0, group="site", label="Night-sky airglow", min=0.0, max=20.0, step=0.1, typical=(0.5, 3.0),
                               help="Multiplier on the approximate OH-airglow spectrum (1 = a typical dark site). Matters for SWIR at night.",
                               valid="Approximate: broadband values typical of dark sites, not a measurement (nightsky.py).")
    moon_illuminated_fraction: float = ctl(0.0, group="site", label="Moon illuminated", min=0.0, max=1.0, step=0.05,
                                           typical=(0.0, 1.0), help="Illuminated fraction of the lunar disc (0 = new, 1 = full).",
                                           valid="Approximate: direct moonlight on the ground only, no scattered moon sky.")
    moon_elevation_deg: float = ctl(30.0, group="site", label="Moon elevation", unit="deg", min=-90.0, max=90.0, step=1.0,
                                    typical=(0.0, 80.0), help="Moon elevation above the horizon (below 0 the moon gives no light).")


SAME_AS_TARGET = "same_as_target"


def _face_material(label: str, help_: str):
    return ctl(SAME_AS_TARGET, group="scene", label=label, choices=MATERIAL_CHOICES,
               help=help_ + " 'same_as_target' uses the target material above.")


def _face_dt(label: str):
    return ctl(0.0, group="scene", label=label, unit="K", min=-100.0, max=500.0, step=0.5, typical=(-5.0, 20.0),
               help="Temperature of this face minus the target skin temperature (an assumption, not solved).")


@dataclass
class NoseCfg:
    material: str = _face_material("Nose material", "Front end face (width × height).")
    delta_t_k: float = _face_dt("Nose ΔT from skin")


@dataclass
class TailCfg:
    material: str = _face_material("Tail material", "Rear end face (width × height).")
    delta_t_k: float = _face_dt("Tail ΔT from skin")


@dataclass
class SideCfg:
    material: str = _face_material("Side material", "Side faces (length × height).")
    delta_t_k: float = _face_dt("Side ΔT from skin")


@dataclass
class BottomCfg:
    material: str = _face_material("Bottom material", "Underside (length × width), seen only when the sensor is below the target.")
    delta_t_k: float = _face_dt("Bottom ΔT from skin")


@dataclass
class TopCfg:
    material: str = _face_material("Top material", "Top face (length × width), the only face seen from straight above.")
    delta_t_k: float = _face_dt("Top ΔT from skin")


@dataclass
class TargetCfg:
    material: str = ctl("vehicle_paint", group="scene", label="Target material", choices=MATERIAL_CHOICES,
                        help="Target surface material (emissivity, albedo, roughness).")
    length_m: float = ctl(6.0, group="scene", label="Target length", unit="m", min=0.0, exclusive_min=True, max=200.0,
                          step=0.1, typical=(1.0, 20.0), help="Size of the target box along its long axis (aspect 0° looks along this axis).")
    width_m: float = ctl(2.5, group="scene", label="Target width", unit="m", min=0.0, exclusive_min=True, max=200.0,
                         step=0.1, typical=(0.5, 10.0), help="Size of the target box across its long axis.")
    height_m: float = ctl(2.5, group="scene", label="Target height", unit="m", min=0.0, exclusive_min=True, max=200.0,
                          step=0.1, typical=(0.5, 10.0), help="Height of the target box (the aim point is at mid-height).")
    aspect_deg: float = ctl(0.0, group="scene", label="Target aspect angle", unit="deg", min=0.0, max=180.0, step=1,
                            typical=(0.0, 180.0),
                            help=("Angle between the target's long axis and the line of sight, seen from above: 0° = nose-on "
                                  "(shows width × height), 90° = broadside (shows length × height), 180° = tail-on. The visible "
                                  "faces and their share of the silhouette follow from this angle and the depression angle."),
                            valid="A box with up to four distinguishable faces and one hot spot; no wings, shadowing or real shape.")
    nose: NoseCfg = ctl(group="scene", help="Front end face (width × height), seen from the nose side.", factory=NoseCfg)
    tail: TailCfg = ctl(group="scene", help="Rear end face (width × height).", factory=TailCfg)
    side: SideCfg = ctl(group="scene", help="Side faces (length × height).", factory=SideCfg)
    top: TopCfg = ctl(group="scene", help="Top face (length × width); the only face seen when looking straight down.", factory=TopCfg)
    bottom: BottomCfg = ctl(group="scene", help="Underside, seen only from below.", factory=BottomCfg)
    altitude_agl_m: float = ctl(0.0, group="scene", label="Target altitude", unit="m", min=0.0, max=30000.0, step=10,
                                typical=(0.0, 10000.0),
                                help=("Height of the target's base above the ground. 0 = on the ground (the background is the ground at the target). "
                                      "Above 0 the background is whatever lies behind the target along the line of sight: the ground if the sensor "
                                      "looks down past the target, sky if it looks up or level. Used in fixed-altitude geometry mode."),
                                valid=("Surface-energy-balance skin temperature, face illumination and the thermal mode use ground-level "
                                       "weather, not the altitude's; prefer the absolute or ΔT mode for an airborne target."))
    hotspot_area_m2: float = ctl(0.0, group="scene", label="Hot spot area", unit="m²", min=0.0, max=100.0, step=0.01,
                                 typical=(0.0, 1.0),
                                 help=("Area of a hot patch (exhaust, nozzle or engine bay) on the end face chosen below; 0 = none. "
                                       "Capped at the end-face area."),
                                 valid="A grey-body patch of assumed temperature; plume gas emission (band-selective) is not modelled.")
    hotspot_temperature_k: float = ctl(600.0, group="scene", label="Hot spot temperature", unit="K", min=200.0, max=3000.0,
                                       step=5, typical=(350.0, 1000.0), help="Absolute temperature of the hot patch.")
    hotspot_emissivity: float = ctl(0.9, group="scene", label="Hot spot emissivity", min=0.0, max=1.0, step=0.01,
                                    typical=(0.5, 1.0), help="Grey emissivity of the hot patch (no reflection term).")
    hotspot_face: str = ctl("tail", group="scene", label="Hot spot on", choices=["tail", "nose"],
                            help="End face carrying the hot patch; it is visible only from that side.")
    temperature_mode: str = ctl("thermal", group="scene", label="Target thermal mode", choices=["thermal", "delta_t", "absolute"],
                                help="thermal: skin energy balance; delta_t: fixed offset from background; absolute: fixed temperature.")
    delta_t_k: float = ctl(5.0, group="scene", label="Target ΔT", unit="K", min=-50.0, max=50.0, step=0.1,
                           typical=(-5.0, 10.0), help="Target minus background temperature (delta_t mode).", when={"scene.target.temperature_mode": "delta_t"})
    temperature_c: float = ctl(40.0, group="scene", label="Target temperature", unit="°C", min=-60.0, max=1000.0, step=0.5,
                               typical=(-20.0, 80.0), help="Target skin temperature (absolute mode).", when={"scene.target.temperature_mode": "absolute"})
    skin_heat_capacity_j_m2k: float = ctl(1.2e4, group="scene", label="Skin heat capacity", unit="J m⁻² K⁻¹", min=0.0,
                                          exclusive_min=True, max=1e6, typical=(2e3, 1e5), log=True,
                                          help="ρ·c·thickness of the target skin (thermal mode).",
                                          valid="Lumped thin-skin model; not validated against field data.", when={"scene.target.temperature_mode": "thermal"})
    internal_heat_w_m2: float = ctl(0.0, group="scene", label="Internal heating", unit="W/m²", min=-500.0, max=5000.0,
                                    step=10, typical=(0.0, 500.0), help="Waste heat conducted into the skin (thermal mode).", when={"scene.target.temperature_mode": "thermal"})
    temperature_sigma_k: float = ctl(3.0, group="scene", label="Target temperature uncertainty (±)", unit="K", min=0.0, max=30.0,
                                     step=0.5,
                                     help=("Half-width of the uniform error on the target's single skin temperature, used only "
                                           "by the uncertainty band (the whole box moves together). Does not change the nominal result."),
                                     valid="An assumed span, not a measured one; ±3-5 K is the README's estimate for the thermal model.")


@dataclass
class SceneCfg:
    background: str = ctl("grass", group="scene", label="Background", choices=MATERIAL_CHOICES,
                          help="Ground material around the target.",
                          valid="Surface energy balance not validated against field data (±3-5 K is realistic).")
    target: TargetCfg = ctl(group="scene", help="Target.", factory=TargetCfg)
    clutter_rms_fraction: float = ctl(0.0, group="scene", label="Clutter rms", min=0.0, max=1.0, step=0.005,
                                      typical=(0.0, 0.1),
                                      help=("Structured background clutter: rms variation of the background's surface-leaving radiance "
                                            "as a fraction of its mean, at resolutions finer than the correlation length. 0 = uniform "
                                            "background (no clutter)."),
                                      valid="Illustrative, not measured: real clutter depends on the scene and is not Gaussian.")
    clutter_corr_length_m: float = ctl(20.0, group="scene", label="Clutter correlation length", unit="m", min=0.0,
                                       exclusive_min=True, max=5000.0, step=0.5, typical=(1.0, 200.0),
                                       help="Ground distance over which the clutter stays correlated (patch size of the texture).")
    clutter_exponent: float = ctl(3.0, group="scene", label="Clutter spectral exponent", min=2.2, max=6.0, step=0.1,
                                  typical=(2.5, 4.0),
                                  help="Power-law exponent p of the clutter spectrum, S(f) ∝ (1+(2πfL)²)^(-p/2). Larger = smoother.")
    materials: dict = ctl(group="scene", help="Custom spectral materials {name: {csv, albedo, k, rho_c, beta, z0, specular}}.",
                          factory=dict, control=False)


@dataclass
class OpticsCfg:
    aperture_diameter_m: float = ctl(0.10, group="sensor", label="Aperture diameter", unit="m", min=0.0, exclusive_min=True,
                                     max=2.0, step=0.005, typical=(0.02, 0.4), help="Entrance-pupil diameter.")
    focal_length_m: float = ctl(0.30, group="sensor", label="Focal length", unit="m", min=0.0, exclusive_min=True, max=10.0,
                                step=0.01, typical=(0.05, 1.5), help="Effective focal length (sets F-number, IFOV, FOV).")
    transmission: float = ctl(0.85, group="sensor", label="Optics transmission", min=0.0, exclusive_min=True, max=1.0,
                              step=0.01, typical=(0.5, 0.95), help="In-band transmission of the optical train.")
    obscuration_ratio: float = ctl(0.0, group="sensor", label="Central obscuration", min=0.0, max=0.8, exclusive_max=True,
                                   step=0.01, typical=(0.0, 0.4), help="Obscuration diameter / aperture diameter.")
    wfe_rms_waves_at_band_center: float = ctl(0.07, group="sensor", label="Wavefront error", unit="waves rms", min=0.0,
                                              max=0.5, step=0.005, typical=(0.02, 0.15),
                                              help="RMS wavefront error at the band-centre wavelength.",
                                              valid="Shannon/Hopkins MTF approximation is valid up to about 0.18 waves rms.")
    jitter_urad_rms: float = ctl(5.0, group="sensor", label="Jitter", unit="µrad rms", min=0.0, max=1000.0, step=0.5,
                                 typical=(1.0, 30.0), help="Line-of-sight jitter per axis.")
    los_rate_urad_s: float = ctl(0.0, group="sensor", label="LOS rate", unit="µrad/s", min=0.0, max=1e6, step=10,
                                 typical=(0.0, 5000.0),
                                 help="Residual line-of-sight rate (smear during integration or thermal time constant).")
    optics_temp_k: float = ctl(293.0, group="sensor", label="Optics temperature", unit="K", min=150.0, max=400.0, step=1,
                               typical=(230.0, 330.0), help="Temperature of the warm optics.")
    emissivity_total: float = ctl(0.10, group="sensor", label="Optics emissivity", min=0.0, max=1.0, step=0.01,
                                  typical=(0.0, 0.3), help="Sum of warm-surface emissivities seen by the detector.")
    cold_shield_efficiency: float = ctl(1.0, group="sensor", label="Cold-shield efficiency", min=0.0, max=1.0, step=0.01,
                                        typical=(0.8, 1.0), help="Fraction of out-of-cone housing view blocked by the cold shield.")
    housing_temp_k: float = ctl(300.0, group="sensor", label="Housing temperature", unit="K", min=150.0, max=400.0, step=1,
                                typical=(230.0, 330.0), help="Temperature of housing seen through an imperfect cold shield.")


@dataclass
class DetectorCfg:
    kind: str = ctl("photon", group="sensor", label="Detector type", choices=["photon", "thermal"],
                    help="photon: cooled quantum detector; thermal: microbolometer.")
    pitch_um: float = ctl(15.0, group="sensor", label="Pixel pitch", unit="µm", min=0.0, exclusive_min=True, max=100.0,
                          step=0.5, typical=(5.0, 30.0), help="Detector pixel pitch.")
    format_px: list = ctl(group="sensor", label="FPA format", unit="px", min=1, max=16384,
                          factory=lambda: [640, 512], help="Focal-plane array columns × rows (sets FOV and FPA size).")
    fill_factor: float = ctl(0.9, group="sensor", label="Fill factor", min=0.0, exclusive_min=True, max=1.0, step=0.01,
                             typical=(0.5, 1.0), help="Photosensitive fraction of the pixel area.")
    qe_peak: float = ctl(0.75, group="sensor", label="Peak QE", min=0.0, exclusive_min=True, max=1.0, step=0.01,
                         typical=(0.3, 0.9), help="Peak quantum efficiency (photon detectors).", when={"detector.kind": "photon"})
    qe_cut_on_um: float = ctl(1.0, group="sensor", label="QE cut-on", unit="µm", min=0.3, max=14.0, step=0.05,
                              typical=(0.5, 3.0), help="Short-wave edge of the detector response.", when={"detector.kind": "photon"})
    qe_cut_off_um: float = ctl(5.3, group="sensor", label="QE cut-off", unit="µm", min=0.5, max=20.0, step=0.05,
                               typical=(1.7, 12.5), help="Long-wave cut-off of the detector response.", when={"detector.kind": "photon"})
    qe_edge_um: float = ctl(0.08, group="sensor", label="QE edge width", unit="µm", min=0.0, exclusive_min=True, max=2.0,
                            step=0.01, typical=(0.02, 0.3), help="10-90 % width of the QE edges.", when={"detector.kind": "photon"})
    temperature_k: float = ctl(77.0, group="sensor", label="Detector temperature", unit="K", min=20.0, max=350.0, step=1.0,
                               typical=(60.0, 300.0), help="Operating temperature of the focal plane; scales the dark current.",
                               valid="Diffusion-limited dark-current scaling (T^3 exp(-Eg/kT)) from the reference temperature; see THEORY.md.",
                               when={"detector.kind": "photon"})
    dark_current_e_s: float = ctl(2.0e4, group="sensor", label="Dark current at reference T", unit="e⁻/s", min=0.0, max=1e12,
                                  typical=(1e2, 1e8), log=True,
                                  help="Dark-current electron rate per pixel at the reference temperature below.", when={"detector.kind": "photon"})
    dark_ref_temp_k: float = ctl(77.0, group="sensor", label="Dark-current reference T", unit="K", min=20.0, max=350.0, step=1.0,
                                 typical=(60.0, 300.0),
                                 help="Temperature at which the dark current above applies; the model scales it to the detector temperature.",
                                 when={"detector.kind": "photon"})
    read_noise_e: float = ctl(40.0, group="sensor", label="Read noise", unit="e⁻", min=0.0, max=5000.0, step=1,
                              typical=(5.0, 300.0), help="Read noise per frame.", when={"detector.kind": "photon"})
    full_well_e: float = ctl(1.0e7, group="sensor", label="Full well", unit="e⁻", min=0.0, exclusive_min=True, max=1e9,
                             typical=(1e5, 2e7), log=True, help="Charge capacity of the pixel integration capacitor.", when={"detector.kind": "photon"})
    adc_bits: int = ctl(14, group="sensor", label="ADC bits", min=1, max=24, step=1, typical=(12, 16),
                        help="ADC resolution over the full well.", when={"detector.kind": "photon"})
    integration_time_ms: float | str = ctl(3.0, group="sensor", label="Integration time", unit="ms", min=0.0,
                                           exclusive_min=True, max=1000.0, step=0.1, typical=(0.05, 20.0), choices=["auto"],
                                           help='Integration time, or "auto" to fill a fraction of the well.', when={"detector.kind": "photon"})
    auto_fill_fraction: float = ctl(0.5, group="sensor", label="Auto well fill", min=0.0, exclusive_min=True, max=1.0,
                                    step=0.05, typical=(0.3, 0.8), help="Target well fill in auto integration mode.", when={"detector.kind": "photon"})
    max_integration_ms: float = ctl(10.0, group="sensor", label="Max integration time", unit="ms", min=0.0,
                                    exclusive_min=True, max=1000.0, step=0.5, typical=(1.0, 33.0),
                                    help="Upper limit of auto integration time.", when={"detector.kind": "photon"})
    fpn_fraction: float = ctl(2.0e-4, group="sensor", label="NUC residual", min=0.0, max=0.1, typical=(1e-5, 1e-3), log=True,
                              help="Residual fixed-pattern noise after 2-point NUC, as a fraction of signal.", when={"detector.kind": "photon"})
    netd_mk_f1: float = ctl(50.0, group="sensor", label="NETD at F/1", unit="mK", min=0.0, exclusive_min=True, max=1000.0,
                            step=1, typical=(20.0, 100.0), help="Bolometer NETD at F/1, 300 K, τ_opt = 1 (thermal detectors).", when={"detector.kind": "thermal"})
    thermal_time_constant_ms: float = ctl(10.0, group="sensor", label="Thermal time constant", unit="ms", min=0.0,
                                          exclusive_min=True, max=100.0, step=0.5, typical=(4.0, 15.0),
                                          help="Bolometer time constant; with a LOS rate it adds exponential smear (thermal detectors).", when={"detector.kind": "thermal"})


@dataclass
class ProcessingCfg:
    frames_integrated: int = ctl(1, group="detection", label="Frames averaged", min=1, max=10000, step=1, typical=(1, 16),
                                 help="Frames averaged before detection (temporal noise falls as 1/√N; FPN does not).")
    pfa_per_pixel: float = ctl(1.0e-6, group="detection", label="Pfa per pixel", min=0.0, exclusive_min=True, max=0.5,
                               exclusive_max=True, typical=(1e-8, 1e-3), log=True,
                               help="False-alarm probability per pixel per decision (sets the threshold).")
    ttp_enabled: bool = ctl(True, group="detection", label="TTP task metric", help="Compute the simplified TTP task probability.")
    task_v50: float = ctl(3.0, group="detection", label="Task V50", unit="cycles", min=0.0, exclusive_min=True, max=50.0,
                          step=0.1, typical=(1.0, 10.0), help="TTP cycles for 50 % task probability.",
                          valid="Placeholder default; calibrate for the task and program.")
    ttp_snr_threshold: float = ctl(2.5, group="detection", label="TTP SNR threshold", min=0.0, exclusive_min=True, max=20.0,
                                   step=0.1, typical=(1.0, 5.0), help="SNR needed by the observer to resolve a modulation.")
    ttp_xi_max_cyc_mrad: float | None = ctl(None, group="detection", label="TTP frequency cap", unit="cycles/mrad", min=0.0,
                                            exclusive_min=True, max=1000.0, typical=(1.0, 50.0),
                                            help="Upper integration limit for TTP; empty = detector Nyquist.")
    phase_mode: str = ctl("mean", group="detection", label="Pixel phase", choices=["mean", "worst", "best"],
                          help="Target-to-pixel sampling phase used for the peak-pixel fraction.")
    clutter_window_px: float = ctl(9.0, group="detection", label="Clutter filter window", unit="px", min=1.0, max=201.0,
                                   step=1, typical=(5.0, 31.0),
                                   help=("Width of the local-mean background subtraction used before thresholding when clutter is on; "
                                         "never narrower than three times the target's extent."))
    detect_polarity: str = ctl("both", group="detection", label="Polarity", choices=["both", "hot", "cold"],
                               help="Detect targets hotter, colder, or either (two-sided threshold).")


@dataclass
class Config:
    name: str = ctl("unnamed", group="meta", label="Name", help="Name of the configuration.")
    band: BandCfg = ctl(group="sensor", help="Spectral band.", factory=BandCfg)
    platform: PlatformCfg = ctl(group="geometry", help="Platform and geometry.", factory=PlatformCfg)
    atmosphere: AtmosphereCfg = ctl(group="atmosphere", help="Atmosphere and weather.", factory=AtmosphereCfg)
    site: SiteCfg = ctl(group="site", help="Site and time.", factory=SiteCfg)
    scene: SceneCfg = ctl(group="scene", help="Scene.", factory=SceneCfg)
    optics: OpticsCfg = ctl(group="sensor", help="Optics.", factory=OpticsCfg)
    detector: DetectorCfg = ctl(group="sensor", help="Detector.", factory=DetectorCfg)
    processing: ProcessingCfg = ctl(group="detection", help="Processing and detection.", factory=ProcessingCfg)
    scenarios: list = ctl(group="meta", help="Named override blocks [{name, <section>: {...}}].", factory=list,
                          control=False)      # [{name, <section>: {overrides}}]

    # ------------------------------------------------------------------ construction
    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        cfg = _build(cls, d or {}, "")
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
        """Schema checks (hard limits, choices) for every field, then cross-field rules."""
        for path, f, value, _cls in _walk(self):
            _check_field(path, f.metadata.get("ctl"), f.type, value, self)
        b, p, a, o, de, s = self.band, self.platform, self.atmosphere, self.optics, self.detector, self.scene
        _require(0.5 <= b.lambda_min_um < b.lambda_max_um <= 14.0, "band wavelengths must satisfy 0.5 <= min < max <= 14 um")
        _require(0.9 <= b.lambda_min_um, "the LBLRTM-fitted band model covers 0.9-14 um")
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
        _require(de.qe_cut_on_um < de.qe_cut_off_um, "detector.qe_cut_on_um must be below qe_cut_off_um")
        _require(isinstance(de.format_px, (list, tuple)) and len(de.format_px) == 2, "detector.format_px must be [columns, rows]")
        _require(self.processing.phase_mode in ("mean", "worst", "best"), "processing.phase_mode invalid")
        _require(self.processing.detect_polarity in ("both", "hot", "cold"), "processing.detect_polarity invalid")
        _require(0 < self.processing.pfa_per_pixel < 0.5, "pfa_per_pixel must be in (0, 0.5)")
        _require(self.scene.target.temperature_mode in ("thermal", "delta_t", "absolute"), "target.temperature_mode invalid")
        _require(self.processing.frames_integrated >= 1, "frames_integrated >= 1")
        if a.fog_visibility_km is not None:
            _require(a.fog_visibility_km > 0.01, "fog_visibility_km must be > 0.01")
        for i, c in enumerate(a.cloud_layers):
            _require(isinstance(c, dict), f"atmosphere.cloud_layers[{i}] must be a mapping")
            _require(not (set(c) - {"base_m", "top_m", "ext_km1"}),
                     f"atmosphere.cloud_layers[{i}]: unknown key(s) {sorted(set(c) - {'base_m', 'top_m', 'ext_km1'})}")
            _require("base_m" in c and "top_m" in c, f"atmosphere.cloud_layers[{i}] needs base_m and top_m")
            _require(all(_is_number(c[k]) for k in c), f"atmosphere.cloud_layers[{i}] values must be numbers")
            _require(0 <= c["base_m"] < c["top_m"] <= 20000, f"atmosphere.cloud_layers[{i}] needs 0 <= base_m < top_m <= 20000")
            _require(0 <= c.get("ext_km1", 45.0) <= 500, f"atmosphere.cloud_layers[{i}].ext_km1 must be in [0, 500]")
        names = material_names(self)
        _require(s.background in names, f"scene.background {s.background!r} is not a known material ({sorted(names)})")
        _require(s.target.material in names, f"scene.target.material {s.target.material!r} is not a known material ({sorted(names)})")
        for fname in ("nose", "tail", "side", "top", "bottom"):
            fm = getattr(s.target, fname).material
            _require(fm == SAME_AS_TARGET or fm in names, f"scene.target.{fname}.material {fm!r} is not a known material")


def material_names(cfg: Config | None = None) -> list[str]:
    from .scene import MATERIALS            # lazy: scene does not depend on config
    names = set(MATERIALS)
    if cfg is not None:
        names |= set(cfg.scene.materials)
    return sorted(names)


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ValueError(f"invalid configuration: {msg}")


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _deep_update(base: dict, upd: dict) -> None:
    for k, v in upd.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_update(base[k], v)
        else:
            base[k] = v


def _coerce(path: str, t, v):
    """Check ``v`` against the field type ``t`` and coerce numbers (int -> float, numeric strings)."""
    args = typing.get_args(t)
    allowed = set(args) if args else {t}
    if v is None:
        _require(type(None) in allowed, f"{path} may not be empty")
        return v
    if float in allowed:
        if isinstance(v, str):
            try:                      # PyYAML parses "1.0e7" (no sign in exponent) as a string
                return float(v)
            except ValueError:
                _require(str in allowed, f"{path} must be a number")
                return v
        _require(_is_number(v), f"{path} must be a number")
        return float(v)
    if int in allowed:
        _require(_is_number(v) and float(v).is_integer(), f"{path} must be an integer")
        return int(v)
    if bool in allowed:
        _require(isinstance(v, bool), f"{path} must be true or false")
        return v
    if str in allowed:
        _require(isinstance(v, str), f"{path} must be a string")
        return v
    if list in allowed:
        _require(isinstance(v, (list, tuple)), f"{path} must be a list")
        return list(v)
    if dict in allowed:
        _require(isinstance(v, dict), f"{path} must be a mapping")
        return v
    return v


def _build(cls, data: dict, prefix: str):
    if not isinstance(data, dict):
        raise ValueError(f"invalid configuration: section '{prefix or cls.__name__}' must be a mapping")
    hints = typing.get_type_hints(cls)
    names = {f.name for f in dc.fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ValueError(f"unknown key(s) {sorted(unknown)} in section '{prefix or cls.__name__}'; valid keys: {sorted(names)}")
    kwargs = {}
    for k, v in data.items():
        t = hints[k]
        path = f"{prefix}.{k}" if prefix else k
        if dc.is_dataclass(t):
            v = _build(t, v, path)
        else:
            v = _coerce(path, t, v)
        kwargs[k] = v
    return cls(**kwargs)


def _walk(obj, prefix: str = ""):
    """Yield (key path, dataclass field, value, owning class) for every leaf field."""
    hints = typing.get_type_hints(type(obj))
    for f in dc.fields(obj):
        path = f"{prefix}.{f.name}" if prefix else f.name
        f.type = hints[f.name]
        v = getattr(obj, f.name)
        if dc.is_dataclass(hints[f.name]):
            yield from _walk(v, path)
        else:
            yield path, f, v, type(obj)


def _check_field(path: str, md: dict | None, t, value, cfg) -> None:
    if not md or value is None:
        return
    choices = md.get("choices")
    if choices == MATERIAL_CHOICES:
        choices = material_names(cfg) + ([SAME_AS_TARGET] if path.endswith(".material") and path != "scene.target.material" and path != "scene.background" else [])
    if isinstance(value, str):
        if choices is not None:
            _require(value in choices, f"{path} must be one of {choices}, not {value!r}")
        return
    values = value if isinstance(value, (list, tuple)) and path == "detector.format_px" else [value]
    for v in values:
        if not _is_number(v):
            continue
        _require(math.isfinite(v), f"{path} must be finite")
        lo, hi = md.get("min"), md.get("max")
        if lo is not None:
            _require(v > lo if md.get("exclusive_min") else v >= lo,
                     f"{path} = {v:g} is below the {'exclusive ' if md.get('exclusive_min') else ''}minimum {lo:g}")
        if hi is not None:
            _require(v < hi if md.get("exclusive_max") else v <= hi,
                     f"{path} = {v:g} is above the {'exclusive ' if md.get('exclusive_max') else ''}maximum {hi:g}")
    if path == "detector.format_px":
        _require(all(_is_number(v) and float(v).is_integer() for v in values), "detector.format_px must hold integers")


# ---------------------------------------------------------------------- schema export
def _type_name(t, path: str) -> tuple[str, bool]:
    args = set(typing.get_args(t)) or {t}
    nullable = type(None) in args
    args.discard(type(None))
    if path == "detector.format_px":
        return "int_pair", nullable
    if args == {float, str}:
        return "float_or_choice", nullable
    name = {float: "float", int: "int", bool: "bool", str: "string", list: "list", dict: "mapping"}[args.pop()]
    return name, nullable


def control_schema() -> dict:
    """JSON-able description of every configuration key, generated from the dataclass metadata.

    Each control edits exactly one key path.  ``min``/``max`` are hard limits enforced by
    :meth:`Config.validate`; ``typical`` is a soft range for slider extents; ``valid`` names the
    model's validity envelope for that input.
    """
    defaults = Config()
    controls = []
    for path, f, value, cls in _walk(defaults):
        md = dict(f.metadata.get("ctl") or {})
        if not md:
            continue
        tname, nullable = _type_name(f.type, path)
        choices = md.pop("choices")
        if choices == MATERIAL_CHOICES:
            choices = material_names() + ([SAME_AS_TARGET] if path not in ("scene.target.material", "scene.background") else [])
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
    return dict(version=SCHEMA_VERSION, groups=GROUPS, controls=controls)
