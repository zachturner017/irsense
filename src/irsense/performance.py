"""Scenario evaluation: atmosphere + scene + sensor -> radiometric responsivity, SNR, Pd vs range.

``Scenario`` is the stable public entry point (CLI, report, tests).  The computation itself lives
in :mod:`irsense.engine`, which splits it into cached stages; ``Scenario`` keeps the attributes and
methods it always had so existing callers work unchanged.
"""
from __future__ import annotations

import numpy as np

from . import engine
from . import propagation as pp
from . import scene as sc
from .config import Config
from .detector import Detector
from .engine import SKY_ELEV_TABLE, Results, detection_threshold, effective_snr  # noqa: F401  (re-exported)
from .optics import Optics
from .sensor import peak_pixel_fraction


class Scenario:
    """Builds the environment once (cached stages 1-2); evaluates sensor performance for any range vector."""

    def __init__(self, cfg: Config, fidelity: str = "full"):
        self.cfg = cfg
        for name, d in cfg.scene.materials.items():       # kept for callers that read scene.MATERIALS
            sc.MATERIALS[name] = engine.resolve_material(cfg, name)
        self.fidelity = fidelity
        self.thermal, _ = engine.thermal_stage(cfg, fidelity)
        self.atmos, _ = engine.atmos_stage(cfg)
        at, th = self.atmos, self.thermal
        self.grid, self.hour, self.weather, self.p0, self.T_air = at.grid, at.hour, at.weather, at.p0, at.T_air
        self.profile, self.hydro = at.profile, at.hydro
        self.sun_el, self.sun_az = at.sun_el, at.sun_az
        self.E_sky, self.sky_table, self.E_sun_norm, self.E_sun_horiz = at.E_sky, at.sky_table, at.E_sun_norm, at.E_sun_horiz
        self.bg, self.tg, self.bg_diurnal, self.tg_diurnal = th.bg, th.tg, th.bg_diurnal, th.tg_diurnal
        self.T_bg, self.T_tg = th.temperatures(cfg, self.hour)
        self.optics = Optics(cfg.optics, cfg.detector.pitch_um)
        self.det = Detector(self.grid, cfg.band, cfg.detector, cfg.optics, self.optics)
        self.lam_s, self.lam_w = engine.effective_wavelengths(self.grid, self.det)

    # ------------------------------------------------------------------ geometry / illumination helpers
    def _illum_at(self, depression_deg):
        return self.atmos.illumination(depression_deg)

    def _scatter_cos(self, dep_deg):
        return engine.scatter_cos(self.cfg, self.atmos, dep_deg)

    def _path_for(self, R_km: float):
        return engine.path_geometry(self.cfg, R_km)

    def target_geometry(self, dep_deg: float, R_km: float):
        return engine.target_geometry(self.cfg, dep_deg, R_km)

    # ------------------------------------------------------------------ evaluation
    def evaluate(self, ranges_km=None, *, fidelity: str | None = None, cancel=None) -> Results:
        return engine.evaluate(self.cfg, ranges_km, fidelity=fidelity or self.fidelity, cancel=cancel,
                               thermal=self.thermal, atmos=self.atmos, det=self.det, opt=self.optics)

    # ------------------------------------------------------------------ synthetic imagery
    def render_image(self, R_km: float, seed: int = 1):
        """Single-frame synthetic image of the target at slant range ``R_km`` (see engine.render_image)."""
        img, _mean, _field, info = engine.render_image(self.cfg, self.thermal, self.atmos, R_km, seed,
                                                       det=self.det, opt=self.optics)
        return img, dict(pix=info["pix"], snr=info["snr"], frac=info["frac"])
