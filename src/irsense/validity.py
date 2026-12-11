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
from .atmosphere import DATA_DIR
from .config import Config

WFE_LIMIT_WAVES = 0.18          # Shannon / Hopkins MTF approximation (optics.mtf_wfe docstring)
LOW_SUN_DEG = 10.0


@lru_cache(maxsize=1)
def envelope() -> dict:
    """Fitted and validated bounds of the atmosphere model, from the data files."""
    bm = np.load(DATA_DIR / "molecular_band_model.npz")
    nu = bm["nu"].astype(float)
    v = np.load(DATA_DIR / "lowtran_validation.npz")
    it, h1, dep, rng = v["itype"], v["h1"].astype(float), v["dep"].astype(float), v["rng"].astype(float)
    slant = it != 1
    return dict(
        band_um=(float(1e4 / nu.max()), float(1e4 / nu.min())),
        altitude_km=(float(h1.min()), float(h1.max())),
        horizontal_km=(float(rng[~slant].min()), float(rng[~slant].max())),
        depression_deg=(float(dep[slant].min()), float(dep[slant].max())),
        n_paths=int(it.size),
    )


def _depressions(cfg: Config) -> tuple[float, float]:
    """Depression angle [deg] at the longest and the shortest range of the sweep that has a line of
    sight (ranges shorter than the sensor height above the aim point have none and give no result)."""
    p = cfg.platform
    if p.mode == "fixed_depression":
        return p.depression_deg, p.depression_deg
    from .atmosphere import depression_for_range
    from .engine import default_ranges
    h_s = p.altitude_agl_m / 1000.0
    h_t = 0.5 * cfg.scene.target.height_m / 1000.0
    R = default_ranges(cfg)
    R = R[R > (h_s - h_t) * 1.0001]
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
              "extrapolated. SWIR (below 2 µm) is not supported yet.")

    a_lo, a_hi = env["altitude_km"]
    h = cfg.platform.altitude_agl_m / 1000.0
    if not a_lo <= h <= a_hi:
        amber(["platform.altitude_agl_m"], "atmosphere.py (path amounts)",
              f"Held-out LOWTRAN7 validation covers sensor altitudes {a_lo:g}–{a_hi:g} km "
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

    if cfg.optics.wfe_rms_waves_at_band_center > WFE_LIMIT_WAVES:
        amber(["optics.wfe_rms_waves_at_band_center"], "optics.py (mtf_wfe)",
              f"The Shannon/Hopkins wavefront-error MTF is an approximation valid up to about {WFE_LIMIT_WAVES} "
              "waves rms.")

    el = sc.sun_position(cfg.site.lat_deg, cfg.site.day_of_year, cfg.site.local_hour)[0]
    if 0.0 < el < LOW_SUN_DEG:
        amber(["site.local_hour", "site.lat_deg", "site.day_of_year"], "propagation.py / scene.py (solar terms)",
              f"Sun {el:.1f}° above the horizon: the single-scatter solar path radiance and the clear-sky solar "
              "irradiance model are least accurate at low sun, and neither is validated.")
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
