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
        """Single-frame synthetic image (electrons) of the target at slant range ``R_km``."""
        cfg, g, det, opt = self.cfg, self.grid, self.det, self.optics
        geom, dep = self._path_for(R_km)
        sp_in = (self.E_sun_norm, self._scatter_cos(dep)) if self.sun_el > 1 else (None, None)
        ps = pp.integrate_path(self.profile, self.hydro, geom, g, E_sun_nu=sp_in[0], cos_theta_scatter=sp_in[1])
        tau, Lp = ps.tau_total[-1], ps.L_path[-1]
        ill = self._illum_at(dep)
        La_t = tau * sc.surface_leaving_radiance(g, self.tg, self.T_tg, ill, dep) + Lp
        La_b = tau * sc.surface_leaving_radiance(g, self.bg, self.T_bg, ill, dep) + Lp
        tw, th, area = self.target_geometry(dep, R_km)
        night = self.sun_el < 0
        r0s = [pp.fried_parameter(geom, lam, cfg.atmosphere.cn2_surface, night) for lam in self.lam_s]
        radial = lambda nu: opt.mtf_system(nu, self.lam_s, self.lam_w, r0_by_lam=r0s, t_int_s=0.0,
                                           pixel_active=1.0, include_pixel=False)
        F, field = peak_pixel_fraction(tw, th, opt.ifov, radial, active_width=np.sqrt(cfg.detector.fill_factor),
                                       phase_mode=cfg.processing.phase_mode, return_field=True)
        if field is None:                       # resolved target: draw a large rectangle
            n = 48
            field = np.zeros((n, n)); a0 = int(n * 0.25); field[a0:n - a0, a0:n - a0] = 1.0
        rng = np.random.default_rng(seed)
        if cfg.detector.kind == "thermal":
            Nb, Nt, sig = 0.0, float(g.integrate(det.S * (La_t - La_b))), 1.0
            img = Nb + np.clip(field, 0, 1) * Nt
            sigma = det.figures_of_merit()["NETD_mK"] * 1e-3 * det.figures_of_merit()["dL_dT"]
            img = img + rng.normal(0, sigma, img.shape); snr = F * Nt / sigma
        else:
            rt, rb = float(det.rate_from_radiance(La_t)), float(det.rate_from_radiance(La_b))
            t = det.integration_time_s(rb)
            Nb, Nt = rb * t, rt * t
            mean = Nb + np.clip(field, 0, 1) * (Nt - Nb)
            nb = det.noise(Nb, t)
            img = rng.poisson(np.maximum(mean + det.self_emission_rate() * t, 0)).astype(float) + \
                rng.normal(0, cfg.detector.read_noise_e, mean.shape) + rng.normal(0, nb.fpn, mean.shape)
            snr = F * (Nt - Nb) / det.noise(Nb + F * (Nt - Nb), t).total
        return img, dict(pix=area / (opt.ifov * R_km * 1e3) ** 2, snr=float(snr), frac=F)
