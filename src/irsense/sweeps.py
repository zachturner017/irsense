"""Parametric sweeps: 2-D trade maps and one-at-a-time sensitivity ranking."""
from __future__ import annotations

import numpy as np

from .config import Config
from .performance import Scenario


def _get(d, path):
    for k in path.split("."):
        d = d[k]
    return d


def _set(d, path, val):
    ks = path.split(".")
    for k in ks[:-1]:
        d = d[k]
    d[ks[-1]] = val


def override_dict(path: str, val) -> dict:
    out: dict = {}
    cur = out
    ks = path.split(".")
    for k in ks[:-1]:
        cur = cur.setdefault(k, {})
    cur[ks[-1]] = val
    return out


def merged(*dicts) -> dict:
    out: dict = {}
    def upd(b, u):
        for k, v in u.items():
            if isinstance(v, dict):
                upd(b.setdefault(k, {}), v)
            else:
                b[k] = v
    for d in dicts:
        upd(out, d)
    return out


def sweep_2d(cfg: Config, x_path: str, x_vals, y_path: str, y_vals, metric: str, range_km: float) -> np.ndarray:
    """metric evaluated at ``range_km`` over a grid of two config parameters -> shape (len(y), len(x))."""
    Z = np.full((len(y_vals), len(x_vals)), np.nan)
    for j, yv in enumerate(y_vals):
        for i, xv in enumerate(x_vals):
            c = cfg.with_overrides(merged(override_dict(x_path, xv), override_dict(y_path, yv)))
            v = Scenario(c).evaluate([range_km])[metric][0]
            Z[j, i] = abs(v) if metric == "snr" else v
    return Z


def tornado(cfg: Config, perturbations: list[tuple[str, str, object, object]], metric: str, range_km: float):
    """perturbations: (label, config_path, low_value, high_value). Returns (base, [(label, lo, hi)])."""
    f = (lambda v: abs(v)) if metric == "snr" else (lambda v: v)
    base = f(Scenario(cfg).evaluate([range_km])[metric][0])
    rows = []
    for label, path, lo, hi in perturbations:
        vals = []
        for v in (lo, hi):
            c = cfg.with_overrides(override_dict(path, v))
            vals.append(f(Scenario(c).evaluate([range_km])[metric][0]))
        rows.append((label, float(vals[0]), float(vals[1])))
    return float(base), rows


def default_perturbations(cfg: Config):
    a, sc, t = cfg.atmosphere, cfg.scene, cfg.scene.target
    return [
        ("visibility 5 ↔ 50 km", "atmosphere.visibility_km", 5.0, 50.0),
        ("RH 20 ↔ 90 %", "atmosphere.rh_pct", 20.0, 90.0),
        ("air temp −10 ↔ +10 K", "atmosphere.air_temp_c", a.air_temp_c - 10, a.air_temp_c + 10),
        ("rain 0 ↔ 5 mm/h", "atmosphere.rain_rate_mm_hr", 0.0, 5.0),
        ("cloud cover 0 ↔ 1", "atmosphere.cloud_cover", 0.0, 1.0),
        ("Cn² 3e-15 ↔ 3e-14", "atmosphere.cn2_surface", 3e-15, 3e-14),
        ("local hour 06 ↔ 14", "site.local_hour", 6.0, 14.0),
        ("background: sand ↔ water", "scene.background", "sand", "water"),
        ("optics WFE 0.03 ↔ 0.15 λ", "optics.wfe_rms_waves_at_band_center", 0.03, 0.15),
        ("jitter 1 ↔ 15 µrad", "optics.jitter_urad_rms", 1.0, 15.0),
        ("optics emissivity 0.05 ↔ 0.3", "optics.emissivity_total", 0.05, 0.30),
        ("QE 0.5 ↔ 0.9", "detector.qe_peak", 0.5, 0.9),
        ("read noise 20 ↔ 150 e⁻", "detector.read_noise_e", 20.0, 150.0),
    ]
