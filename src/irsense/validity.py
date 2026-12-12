"""Where a configuration leaves the envelope the model was fitted or validated for.

Each check returns an *amber* notice (the run proceeds; the number is less trustworthy) naming the
config keys involved, the module whose model is stretched and the reason. Hard limits (red: the
run is refused) are the schema limits enforced by :meth:`irsense.config.Config.validate`.

The atmosphere bounds are read from the shipped data files, never typed in:

* the band-model wavenumber grid in ``molecular_band_model.npz`` (fitted range);
* the held-out LOWTRAN7 paths in ``lowtran_validation.npz`` (sensor altitudes, horizontal path
  lengths and slant-path depression angles that ``irsense validate`` covers).
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from . import scene as sc
from . import atmosphere as atm
from .atmosphere import DATA_DIR
from .config import Config

from .validation import BANDS as _BANDS  # noqa: E402

_BAND_LIMITS = dict(_BANDS)
WFE_LIMIT_WAVES = 0.18          # Shannon / Hopkins MTF approximation (optics.mtf_wfe docstring)
LOW_SUN_DEG = 10.0
SWIR_LIMIT_UM = 2.6              # a band that starts below this sees reflected light and airglow


@lru_cache(maxsize=1)
def envelope() -> dict:
    """Fitted and validated bounds of the atmosphere model, from the data files.

    Uses the LBLRTM reference file when it is installed (it also supplies the longest validated path and
    which bands met their targets), otherwise the Phase 0 LOWTRAN7 file.
    """
    bm = np.load(DATA_DIR / atm.BAND_MODEL_FILE)
    nu = bm["nu"].astype(float)
    out = dict(band_um=(float(1e4 / nu.max()), float(1e4 / nu.min())), missed_bands={})
    ref = lblrtm_reference()
    if ref is not None:
        kind = np.asarray(ref["kind"]).astype(str)
        h = np.concatenate([ref["h1"], ref["h2"][kind == "air"]]).astype(float)
        path = (kind == "horizontal") | (kind == "air")
        down = kind == "down"
        from .validation import evaluate_lblrtm
        res = evaluate_lblrtm(ref)
        out.update(
            reference="LBLRTM", altitude_km=(float(h.min()), float(h.max())),
            horizontal_km=(float(ref["rng"][path].min()), float(ref["rng"][path].max())),
            depression_deg=(float(ref["dep"][down].min()), float(ref["dep"][down].max())),
            n_paths=int(len(kind)), missed_bands={k: (b["rms"], b["target"]) for k, b in res["bands"].items()
                                                  if not b["meets_target"]})
        return out
    v = np.load(DATA_DIR / "lowtran_validation.npz")
    it, h1, dep, rng = v["itype"], v["h1"].astype(float), v["dep"].astype(float), v["rng"].astype(float)
    slant = it != 1
    out.update(reference="LOWTRAN7", altitude_km=(float(h1.min()), float(h1.max())),
               horizontal_km=(float(rng[~slant].min()), float(rng[~slant].max())),
               depression_deg=(float(dep[slant].min()), float(dep[slant].max())), n_paths=int(it.size))
    return out


def lblrtm_reference():
    from .validation import load_lblrtm_reference
    return load_lblrtm_reference()


def _depressions(cfg: Config) -> tuple[float, float]:
    """Depression angle [deg] at the longest and the shortest range of the sweep that has a line of
    sight (ranges shorter than the sensor height above the aim point have none and give no result)."""
    p = cfg.platform
    if p.mode == "fixed_depression":
        return p.depression_deg, p.depression_deg
    from .atmosphere import depression_for_range
    from .engine import default_ranges
    h_s = p.altitude_agl_m / 1000.0
    from .engine import target_aim_height_km
    h_t = target_aim_height_km(cfg)
    R = default_ranges(cfg)
    R = R[R > abs(h_s - h_t) * 1.0001]
    if R.size == 0:
        return float("nan"), float("nan")
    d = depression_for_range(h_s, h_t, R)
    return float(np.min(d)), float(np.max(d))


def check(cfg: Config) -> list[dict]:
    """Amber notices for ``cfg``: ``{level, label, keys, module, reason}``."""
    env = envelope()
    out: list[dict] = []

    def amber(keys, module, reason):
        out.append(dict(level="amber", label="outside validated range", keys=list(keys), module=module, reason=reason))

    lo, hi = env["band_um"]
    b = cfg.band
    if b.lambda_min_um < lo or b.lambda_max_um > hi:
        keys = [k for k, bad in (("band.lambda_min_um", b.lambda_min_um < lo), ("band.lambda_max_um", b.lambda_max_um > hi))
                if bad]
        amber(keys, "atmosphere.py (MolecularBandModel)",
              f"The band model is fitted over {lo:.2f}–{hi:.2f} µm; outside that the molecular absorption is "
              "extrapolated.")

    a_lo, a_hi = env["altitude_km"]
    h = cfg.platform.altitude_agl_m / 1000.0
    if not a_lo <= h <= a_hi:
        amber(["platform.altitude_agl_m"], "atmosphere.py (path amounts)",
              f"Held-out {env['reference']} validation covers sensor altitudes {a_lo:g}–{a_hi:g} km "
              f"({env['n_paths']} paths); {h:g} km is outside it.")

    d_lo, d_hi = env["depression_deg"]
    dep_far, dep_near = _depressions(cfg)
    keys = (["platform.depression_deg"] if cfg.platform.mode == "fixed_depression"
            else ["platform.ranges.stop_km", "platform.ranges.start_km", "platform.altitude_agl_m"])
    if np.isfinite(dep_far) and dep_far < d_lo:
        amber(keys, "atmosphere.py (path amounts)",
              f"Slant paths are validated for depression angles {d_lo:g}–{d_hi:g}°; the longest range looks down "
              f"at {dep_far:.1f}°.")
    if np.isfinite(dep_near) and dep_near > d_hi:
        amber(keys, "atmosphere.py (path amounts)",
              f"Slant paths are validated for depression angles {d_lo:g}–{d_hi:g}°; the shortest range looks down "
              f"at {dep_near:.1f}°.")

    r_lo, r_hi = env["horizontal_km"]
    from .engine import default_ranges
    r_max = float(np.max(default_ranges(cfg)))
    if env["reference"] == "LBLRTM" and r_max > r_hi:   # the LOWTRAN7 set stopped at 20 km; not flagged against it
        amber(["platform.ranges.stop_km"], "atmosphere.py (path amounts)",
              f"Held-out {env['reference']} paths reach {r_hi:g} km; the range sweep goes to {r_max:g} km, "
              "so the longest ranges are extrapolated.")

    for band, (rms, target) in env["missed_bands"].items():
        lam_lo, lam_hi = _BAND_LIMITS[band]
        if b.lambda_min_um < lam_hi and b.lambda_max_um > lam_lo:
            amber(["band.lambda_min_um", "band.lambda_max_um"], "atmosphere.py (MolecularBandModel)",
                  f"Against {env['reference']} the band model misses its target in {band}: rms {rms:.3f} "
                  f"(target {target:.2f}); transmittance there is less trustworthy than elsewhere.")
            break

    if cfg.optics.wfe_rms_waves_at_band_center > WFE_LIMIT_WAVES:
        amber(["optics.wfe_rms_waves_at_band_center"], "optics.py (mtf_wfe)",
              f"The Shannon/Hopkins wavefront-error MTF is an approximation valid up to about {WFE_LIMIT_WAVES} "
              "waves rms.")

    el = sc.sun_position(cfg.site.lat_deg, cfg.site.day_of_year, cfg.site.local_hour)[0]
    if 0.0 < el < LOW_SUN_DEG:
        amber(["site.local_hour", "site.lat_deg", "site.day_of_year"], "propagation.py / scene.py (solar terms)",
              f"Sun {el:.1f}° above the horizon: the single-scatter solar path radiance and the clear-sky solar "
              "irradiance model are least accurate at low sun, and neither is validated.")

    if b.lambda_min_um < SWIR_LIMIT_UM:
        a_ = cfg.atmosphere
        keys = ["site.local_hour", "site.lat_deg", "site.day_of_year"]
        hazy = a_.visibility_km < 10.0 or bool(a_.fog_visibility_km) or a_.rain_rate_mm_hr > 0 or a_.cloud_cover > 0.3
        if el > 0.0 and (hazy or el < 15.0):
            why = ("haze, fog, rain or cloud" if hazy else f"the low sun ({el:.1f}°)")
            amber(keys + ["atmosphere.visibility_km", "atmosphere.cloud_cover"], "propagation.py (single-scatter solar terms)",
                  f"Reflected sunlight dominates SWIR scene radiance, and the model scatters it once only. With {why} "
                  "multiple scattering matters, so sky and path radiance are probably underestimated; the size of the "
                  "error was not measured against a reference code (docs/THEORY.md).")
        if el <= 0.0:
            twi = el > -18.0
            amber(keys + ["site.airglow_scale", "site.moon_illuminated_fraction"], "nightsky.py (airglow, moonlight)",
                  ("Twilight: scattered twilight sky is not modelled, only airglow and moonlight. " if twi else "")
                  + "The night-sky radiance is approximate (typical dark-site airglow, direct moonlight only; "
                    "not compared with a measurement). Scale it with site.airglow_scale.")
        amber(["scene.background", "scene.target.material"], "scene.py (shortwave reflectance)",
              "Shortwave reflectance of the built-in materials is approximate: constructed from published spectral "
              "shapes, not copied from or compared with measured spectra (docs/MATERIALS.md). Load measured spectra "
              "for a real trade study.")
    if cfg.scene.target.altitude_agl_m > 0.0 and cfg.platform.mode == "fixed_altitude":
        amber(["scene.target.altitude_agl_m", "scene.target.temperature_mode"], "engine.py (airborne target)",
              "For an airborne target the skin temperature comes from the surface energy balance with ground-level "
              "weather (no altitude lapse, no airspeed heating), face illumination uses ground-level sky and sun, and the "
              "background behind it is a second path (ground, or sky out to space). None of this was compared with a "
              "reference; use the absolute or ΔT thermal mode to set the skin temperature yourself.")
    if cfg.scene.clutter_rms_fraction > 0.0:
        amber(["scene.clutter_rms_fraction", "scene.clutter_corr_length_m", "scene.clutter_exponent", "processing.clutter_window_px"],
              "clutter.py (parametric clutter)",
              "Clutter is a power-law random field with user-set rms, correlation length and exponent. These are "
              "illustrative, not measured for any scene; real clutter is non-Gaussian, so the false-alarm rate at the "
              "Gaussian threshold is optimistic. Edges, sampling and ground foreshortening are not modelled.")
    return out


def result_notices(res) -> list[dict]:
    """Notices that depend on the computed result rather than the inputs alone."""
    out = []
    wf = np.asarray(res.data.get("well_fill", []), float)
    if wf.size and np.nanmax(np.where(np.isfinite(wf), wf, 0.0)) > 1.0:
        bad = res.range_km[np.isfinite(wf) & (wf > 1.0)]
        out.append(dict(level="amber", label="pixel saturates", keys=["detector.integration_time_ms", "detector.auto_fill_fraction",
                                             "detector.full_well_e"],
                        module="detector.py (well capacity)",
                        reason=(f"The target pixel over-fills the well (up to {100 * np.nanmax(wf):.0f} %) at "
                                f"{bad.min():.3g}–{bad.max():.3g} km. The model does not clip at full well, so the SNR "
                                "there is not physical: shorten the integration time or lower the auto fill fraction.")))
    return out
