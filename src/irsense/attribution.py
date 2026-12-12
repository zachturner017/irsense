"""What changed: split the change in a headline number between the stages of the signal chain.

After an edit the app shows how much of the change in range at Pd 0.9 comes from each stage. The
photon signal chain at each range is a function of six groups of quantities:

==============  =====================================================================  ============
stage           quantities                                                             symbol
==============  =====================================================================  ============
surface         target and background surface-leaving radiance (temperature,           L_t, L_b
                emissivity, reflected sky and sun)
transmission    path transmittance                                                     τ
path radiance   path emission and scattered sunlight                                   L_path
blur            fraction of the brightest pixel filled by the target (optics, jitter,  F
                turbulence, target size, pixel)
sensor          optics collection, spectral response, integration time and noise      (detector)
threshold       detection threshold k (Pfa, polarity)                                  k
==============  =====================================================================  ============

Each group is evaluated for the old and the new configuration at the same ranges (the new
configuration's sweep). The effect of a stage is the symmetric one-at-a-time swap

    e_i = ½ [ (m(old with stage i new) − m(old)) + (m(new) − m(new with stage i old)) ]

so swapping a stage that did not change gives exactly zero, and swapping every stage reproduces
the total. Stages interact (Pd is non-linear), so Σ e_i differs from the total; the difference is
reported as ``interaction``. This is the standard first-order (one-factor-at-a-time) sensitivity
decomposition with symmetric differences (one-at-a-time designs: Saltelli et al., *Global
Sensitivity Analysis: The Primer*, Wiley 2008).

The metric is the range at Pd 0.9 when the old, new and every swapped evaluation cross 0.9 inside
the sweep; otherwise the SNR at the detail range relative to the detection threshold,
20 log10(SNR_eff / k) in dB, which is defined everywhere and also moves with Pfa (SNR_eff below
10⁻⁶ is clipped there). A band edit changes the spectral grid, so stages cannot be swapped; only the total is
reported then.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import norm

from . import engine
from . import scene as sc
from .config import Config
from .detector import Detector
from .optics import Optics
from .sensor import peak_pixel_fraction

STAGES = ("surface", "transmission", "path", "blur", "sensor", "threshold")
STAGE_LABELS = {
    "surface": "Surface radiance (temperature, emissivity, reflection)",
    "transmission": "Atmospheric transmission",
    "path": "Path radiance",
    "blur": "Blur and sampling (optics, jitter, turbulence, target size)",
    "sensor": "Collection, detector and noise",
    "threshold": "Detection threshold (Pfa, polarity)",
}


@dataclass
class Parts:
    """Everything the photon SNR at each range depends on, grouped by stage."""
    range_km: np.ndarray
    Lt: np.ndarray            # surface
    Lb: np.ndarray            # surface
    tau: np.ndarray           # transmission
    Lp: np.ndarray            # path
    F: np.ndarray             # blur
    det: Detector             # sensor
    nfr: int                  # sensor
    kpfa: float               # threshold
    polarity: str             # threshold
    grid_key: tuple


def parts(cfg: Config, ranges_km, *, fidelity: str = "full", cancel=None) -> Parts:
    """Stage quantities for ``cfg`` at ``ranges_km`` (all must have a line of sight); uses the stage caches.

    Same equations as :func:`irsense.engine.sensor_stage` (photon branch);
    ``tests/test_attribution.py`` checks that :func:`snr` reproduces its SNR.
    """
    if cfg.detector.kind != "photon":
        raise ValueError("attribution is implemented for photon detectors")
    thermal, _ = engine.thermal_stage(cfg, fidelity)
    atmos, _ = engine.atmos_stage(cfg)
    paths, _ = engine.path_stage(cfg, atmos, np.asarray(ranges_km, float), cancel)
    if not all(p.valid for p in paths):
        raise ValueError("every range needs a line of sight")
    if any(p.bg_kind != "same" for p in paths):
        raise ValueError("stage attribution is not implemented for an airborne target with ground or sky behind it")
    g = atmos.grid
    opt = Optics(cfg.optics, cfg.detector.pitch_um)
    det = Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    lam_s, lam_w = engine.effective_wavelengths(g, det)
    T_bg, T_tg = thermal.temperatures(cfg, atmos.hour)
    R = np.array([p.range_km for p in paths])
    dep = np.array([p.depression_deg for p in paths])
    tau = np.stack([p.tau for p in paths])
    Lp = np.stack([p.L_path for p in paths])
    ills = [atmos.illumination(d) for d in dep]
    Lt = np.stack([engine.target_radiance(cfg, g, thermal.tg, T_tg, il, d) for il, d in zip(ills, dep)])
    Lb = np.stack([sc.surface_leaving_radiance(g, thermal.bg, T_bg, il, d) for il, d in zip(ills, dep)])
    tw, th, _ = engine.target_geometry(cfg, dep, R)
    t_est = det.integration_time_s(det.rate_from_radiance(tau * Lb + Lp))
    active = np.sqrt(cfg.detector.fill_factor)
    F = np.empty(R.size)
    for j, p in enumerate(paths):
        engine._check(cancel)
        r0 = [engine.pp.fried_from_integral(p.turb_integral, lam) for lam in lam_s]

        def radial(nu, r0=r0):
            return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=0.0, pixel_active=1.0, include_pixel=False)
        F[j] = peak_pixel_fraction(tw[j], th[j], opt.ifov, radial, smear_rad=cfg.optics.los_rate_urad_s * 1e-6 * t_est[j],
                                   active_width=active, phase_mode=cfg.processing.phase_mode)
    return Parts(R, Lt, Lb, tau, Lp, F, det, cfg.processing.frames_integrated, engine.detection_threshold(cfg),
                 cfg.processing.detect_polarity, (float(g.nu[0]), float(g.nu[-1]), int(g.nu.size)))


def snr(p: Parts) -> np.ndarray:
    """Signed brightest-pixel SNR at each range (photon detector)."""
    La_t, La_b = p.tau * p.Lt + p.Lp, p.tau * p.Lb + p.Lp
    rb, rt = p.det.rate_from_radiance(La_b), p.det.rate_from_radiance(La_t)
    t = p.det.integration_time_s(rb)
    Nb, Nt = rb * t, rt * t
    dN = p.F * (Nt - Nb)
    return dN / p.det.noise(Nb + dN, t, p.nfr).total


def pd(p: Parts) -> np.ndarray:
    s = snr(p)
    eff = np.abs(s) if p.polarity == "both" else (s if p.polarity == "hot" else -s)
    return norm.sf(p.kpfa - eff)


_FIELDS = {"surface": ("Lt", "Lb"), "transmission": ("tau",), "path": ("Lp",), "blur": ("F",),
           "sensor": ("det", "nfr"), "threshold": ("kpfa", "polarity")}


def swap(base: Parts, donor: Parts, stage: str) -> Parts:
    """``base`` with one stage's quantities taken from ``donor``."""
    d = dict(base.__dict__)
    for f in _FIELDS[stage]:
        d[f] = getattr(donor, f)
    return Parts(**d)


def _det_signature(d: Detector) -> tuple:
    """What the photon chain reads from the detector and optics (jitter, focal length etc. act through F)."""
    return (d.cfg, d.A_pix, d.optics.omega_eff, d.ocfg.transmission, d.self_emission_rate(), d.lsb_e)


def _stage_changed(a: Parts, b: Parts, stage: str) -> bool:
    for f in _FIELDS[stage]:
        x, y = getattr(a, f), getattr(b, f)
        if isinstance(x, Detector):
            if _det_signature(x) != _det_signature(y) or not np.array_equal(x.S, y.S):
                return True
        elif isinstance(x, np.ndarray):
            if x.shape != y.shape or not np.array_equal(x, y):
                return True
        elif x != y:
            return True
    return False


def attribute(old: Config, new: Config, *, ranges_km=None, detail_km: float | None = None, cancel=None) -> dict:
    """Split the change in range at Pd 0.9 (or detail-range SNR over threshold, dB) from ``old`` to ``new`` by stage."""
    R = engine.default_ranges(new) if ranges_km is None else np.asarray(ranges_km, float)
    if any(c.scene.target.altitude_agl_m > 0 and c.platform.mode == "fixed_altitude" for c in (old, new)):
        return dict(separable=False, stages=[],
                    reason="the stages cannot be separated for an airborne target (its background is a second path)")
    for c in (old, new):                                   # keep ranges with a line of sight in both
        engine._check(cancel)
        paths, _ = engine.path_stage(c, engine.atmos_stage(c)[0], R, cancel)
        R = R[np.array([p.valid for p in paths], bool)]
        if R.size == 0:
            break
    if R.size < 2:
        return dict(separable=False, reason="fewer than two ranges with a line of sight", stages=[])
    a, b = parts(old, R, cancel=cancel), parts(new, R, cancel=cancel)
    engine._check(cancel)
    Rd = float(detail_km if detail_km is not None else engine.default_detail_range(new))
    j = int(np.argmin(np.abs(np.log(R / Rd))))

    def pd90(p):
        return engine.range_at_pd(R, pd(p), 0.9)

    def snr_db(p):
        s = snr(p)[j]
        eff = abs(s) if p.polarity == "both" else (s if p.polarity == "hot" else -s)
        return float(20 * np.log10(max(eff, 1e-6) / p.kpfa))

    if a.grid_key != b.grid_key:
        h0, h1 = pd90(a), pd90(b)
        if h0["status"] == h1["status"] == "within":
            metric, unit, m0, m1 = "range_pd90", "km", h0["value_km"], h1["value_km"]
        else:
            metric, unit, m0, m1 = "snr_db", "dB", snr_db(a), snr_db(b)
        return dict(separable=False, reason="the band changed, so the spectral grids differ and stages cannot be swapped",
                    metric=metric, unit=unit, old=m0, new=m1, total=m1 - m0, stages=[], range_km=float(R[j]))

    changed = [s for s in STAGES if _stage_changed(a, b, s)]
    evals = {"old": a, "new": b}
    for s in changed:
        evals[f"old+{s}"] = swap(a, b, s)
        evals[f"new-{s}"] = swap(b, a, s)
    heads = {k: pd90(p) for k, p in evals.items()}
    if all(h["status"] == "within" for h in heads.values()):
        metric, unit = "range_pd90", "km"
        m = {k: h["value_km"] for k, h in heads.items()}
    else:
        metric, unit = "snr_db", "dB"
        m = {k: snr_db(p) for k, p in evals.items()}
    total = m["new"] - m["old"]
    stages = []
    for s in STAGES:
        e = 0.5 * ((m[f"old+{s}"] - m["old"]) + (m["new"] - m[f"new-{s}"])) if s in changed else 0.0
        stages.append(dict(stage=s, label=STAGE_LABELS[s], effect=float(e), changed=s in changed))
    interaction = total - sum(x["effect"] for x in stages)
    return dict(separable=True, metric=metric, unit=unit, old=float(m["old"]), new=float(m["new"]), total=float(total),
                stages=stages, interaction=float(interaction), range_km=float(R[j]))
