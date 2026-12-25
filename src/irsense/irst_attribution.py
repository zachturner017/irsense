"""What changed on the IRST page: split the change in range at Pd 0.9 between the stages of the point-source chain.

The IRST counterpart of :mod:`irsense.attribution` (which takes the imager ``Config`` only). The confirmed Pd at each
range of :func:`irsense.irst.evaluate` is a function of seven groups of quantities:

==============  ======================================================================  ==========================
stage           quantities                                                              set by
==============  ======================================================================  ==========================
source          spectral intensity (emitted and reflected), area of background it       source.*, and the light it
                hides; log-normal fluctuation spread                                    reflects (atmosphere, site)
transmission    path transmittance to the source                                        atmosphere, site, geometry
background      apparent radiance behind the source (sky path radiance, or the          atmosphere, site, geometry,
                surface or cloud through its own path) and its clutter base             background.*
blur            fraction of the point image in the brightest pixel (optics, jitter,    optics, detector pitch,
                turbulence, smear, pixel phase)                                         scan rate, phase mode
sensor          aperture, optics transmission, spectral response, integration-time      optics, detector, frame
                limits (frame period, smear limit) and the noise model                  rate, scan
clutter         clutter rms, its MTF-filtered fraction, cloud-edge density              clutter.*, background.*
threshold       threshold k from the false-alarm rate, M of N, looks available          detection.*, scan
==============  ======================================================================  ==========================

The effect of a stage is the symmetric one-at-a-time swap used by :mod:`irsense.attribution`,

    e_i = ½ [ (m(old with stage i new) − m(old)) + (m(new) − m(new with stage i old)) ],

so an unchanged stage gives exactly zero, a change confined to one stage is attributed to it in full, and the rest of
the total is reported as ``interaction``. The metric is the range at Pd 0.9 when every evaluation crosses 0.9 inside the
sweep, otherwise 20 log10(SNR / k) at the detail range in dB. A band edit changes the spectral grid, so stages cannot be
swapped; only the total is reported then.

The integration time is recomputed from the (possibly swapped) background and the sensor's caps, as the evaluation does;
the blur fraction and the clutter's MTF-filtered fraction are held at their own configuration's values (they depend on the
integration time only through smear). :func:`snr` and :func:`pd` reproduce ``irst.evaluate`` (``tests/test_irst_attribution.py``).
Only the stage split is new here; no physics is added.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from . import engine
from . import propagation as pp
from . import scene as sc
from .attribution import _det_signature
from .clutter import filtered_fraction
from .detector import Detector
from .irst import (_cloud_background, aperture_area_m2, cox_munk_glint_factor, excess_nu, hidden_area_nu, pd_fluctuating,
                   band_power_w, point_pixel_fraction, radiance_beyond, readout_state, reflected_intensity_nu, scan_timing,
                   signal_rate_e_s, source_intensity_nu, thermal_point_snr, threshold_sigma, to_imager_config)
from .irst_config import IrstConfig
from .optics import Optics

STAGES = ("source", "transmission", "background", "blur", "sensor", "clutter", "threshold")
STAGE_LABELS = {
    "source": "Source intensity (temperature, area, emissivity, fluctuation)",
    "transmission": "Atmospheric transmission to the source",
    "background": "Background and path radiance behind the source",
    "blur": "Blur and sampling (optics, jitter, turbulence, smear)",
    "sensor": "Collection, detector, integration time and noise",
    "clutter": "Clutter (rms, filtering, cloud edges)",
    "threshold": "Detection threshold (false-alarm rate, M of N)",
}


@dataclass(frozen=True)
class Sensor:
    det: Detector
    A_ap: float
    tau_opt: float
    t_cap: np.ndarray          # per range: frame period, and the smear limit when panoramic
    nfr: int


@dataclass(frozen=True)
class Parts:
    """Everything the IRST confirmed Pd at each range depends on, grouped by stage."""
    range_km: np.ndarray
    I_nu: np.ndarray           # source
    A_hid: np.ndarray          # source
    sigma_fl: float            # source
    tau: np.ndarray            # transmission
    La_b: np.ndarray           # background
    L_beyond: np.ndarray       # background
    bg_base: np.ndarray        # background
    edge_dL: np.ndarray        # background
    F: np.ndarray              # blur
    sensor: Sensor             # sensor
    clutter: tuple             # (rms fraction, filtered fraction per range, edge density, edges on)
    threshold: tuple           # (k, m, n, looks_ok)
    grid: object
    grid_key: tuple


def _scalar_ok(paths) -> np.ndarray:
    return np.array([p.valid for p in paths], bool)


def parts(icfg: IrstConfig, ranges_km, *, cancel=None) -> Parts:
    """Stage quantities for ``icfg`` at ``ranges_km`` (every range must have a line of sight); uses the stage caches.

    Same equations and order as :func:`irsense.irst.evaluate`.
    """
    icfg, ro_info = readout_state(icfg)
    cfg = to_imager_config(icfg)
    ranges = np.atleast_1d(np.asarray(ranges_km, float))
    atmos, _ = engine.atmos_stage(cfg)
    paths, _ = engine.path_stage(cfg, atmos, ranges, cancel)
    if not _scalar_ok(paths).all():
        raise ValueError("every range needs a line of sight")
    g = atmos.grid
    opt = Optics(cfg.optics, cfg.detector.pitch_um)
    det = Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    lam_s, lam_w = engine.effective_wavelengths(g, det)
    src, dcfg, cl, bcfg, scn = icfg.source, icfg.detection, icfg.clutter, icfg.background, icfg.scan
    cols, rows = cfg.detector.format_px
    npix = int(cols) * int(rows)
    looks_s = dcfg.frame_rate_hz / dcfg.frames_integrated
    fov_deg = (float(cols) * opt.ifov * 180 / np.pi, float(rows) * opt.ifov * 180 / np.pi)
    timing = scan_timing(icfg, fov_deg, opt.ifov)
    m, n_eff = dcfg.confirm_m, timing["n_eff"]
    sigma_fl = src.fluct_sigma if src.fluctuation == "lognormal" else 0.0
    I_nu = source_intensity_nu(g.nu, src) + reflected_intensity_nu(src.area_m2, src.emissivity, atmos.illumination(0.0))
    A_ap = aperture_area_m2(cfg.optics.aperture_diameter_m, cfg.optics.obscuration_ratio)
    h_s_km = icfg.geometry.sensor_altitude_m / 1000.0

    R = ranges
    dep = np.array([p.depression_deg for p in paths])
    tau = np.stack([p.tau for p in paths])
    kinds = [p.bg_kind for p in paths]
    Lb = np.zeros_like(tau)
    if any(k != "sky" for k in kinds):
        if bcfg.kind == "sea":
            bg_mat, T_bg = sc.MATERIALS["water"], bcfg.sea_temperature_k
        else:
            thermal, _ = engine.thermal_stage(cfg)
            bg_mat = thermal.bg
            T_bg, _T_tg = thermal.temperatures(cfg, atmos.hour)
        for j, d in enumerate(dep):
            if kinds[j] != "sky":
                Lb[j] = sc.surface_leaving_radiance(g, bg_mat, T_bg, atmos.illumination(d), d)
                if bcfg.kind == "sea" and bcfg.sea_glint:
                    Gf = cox_munk_glint_factor(atmos.sun_el, atmos.sun_az, abs(d), (icfg.geometry.los_azimuth_deg + 180.0) % 360.0,
                                               bcfg.sea_wind_ms)
                    Lb[j] = Lb[j] + Gf * atmos.E_sun_norm
    La_b, bg_base, _surf = engine.background_apparent(paths, Lb)
    edge_dL = np.zeros_like(La_b)
    for j, k in enumerate(kinds):
        if k == "sky" and bcfg.kind == "cloud":
            cb = _cloud_background(cfg, atmos, g, h_s_km, dep[j], R[j], paths[j], bcfg)
            if cb is not None:
                La_b[j], clear = cb
                bg_base[j] = La_b[j]
                edge_dL[j] = np.abs(La_b[j] - clear)

    t_cap = np.full(R.size, ro_info["t_int_cap_s"])
    scan_rate_rad = 0.0
    if scn.mode == "panoramic":
        scan_rate_rad = np.radians(scn.scan_rate_deg_s)
        t_cap = np.minimum(t_cap, timing["t_smear_s"])
    t = _smear_time(det, La_b, t_cap)
    r0s = [[pp.fried_from_integral(p.turb_integral, lam) for lam in lam_s] for p in paths]
    active = np.sqrt(cfg.detector.fill_factor)
    F = np.empty(R.size)
    gfrac = np.zeros(R.size)
    edge_on = bcfg.kind == "cloud" and bcfg.cloud_edge_density > 0 and bool(np.any(edge_dL > 0))
    for j in range(R.size):
        engine._check(cancel)

        def radial(nu, r0=r0s[j]):
            return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=0.0, pixel_active=1.0, include_pixel=False)
        F[j] = point_pixel_fraction(opt.ifov, radial, active_width=active,
                                    smear_rad=(cfg.optics.los_rate_urad_s * 1e-6 + scan_rate_rad) * t[j], phase_mode=dcfg.phase_mode)
        if cl.clutter_rms_fraction > 0 or edge_on:
            def mtf_c(nu, r0=r0s[j], te=float(t[j])):
                return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=te, pixel_active=active)
            gfrac[j] = filtered_fraction(cl.clutter_corr_mrad * 1e-3, cl.clutter_exponent, mtf_c, opt.ifov,
                                         0.5 * cl.clutter_window_px * opt.ifov)
    n_thr = max(n_eff, m)
    _pfa, k = threshold_sigma(dcfg.false_alarms_per_hour, npix, looks_s, m, n_thr)
    return Parts(range_km=R, I_nu=I_nu, A_hid=hidden_area_nu(g.nu, src), sigma_fl=sigma_fl, tau=tau, La_b=La_b, L_beyond=radiance_beyond(La_b, paths, g.nu, atmos.T_air),
                 bg_base=bg_base, edge_dL=edge_dL, F=F,
                 sensor=Sensor(det=det, A_ap=A_ap, tau_opt=cfg.optics.transmission, t_cap=t_cap, nfr=dcfg.frames_integrated),
                 clutter=(cl.clutter_rms_fraction, gfrac, bcfg.cloud_edge_density, edge_on),
                 threshold=(k, m, n_thr, n_eff >= m), grid=g,
                 grid_key=(float(g.nu[0]), float(g.nu[-1]), int(g.nu.size)))


def _smear_time(det: Detector, La_b, t_cap) -> np.ndarray:
    """The integration time (photon crystal), or the bolometer's time constant (thermal crystal), as irst.evaluate uses."""
    if det.cfg.kind == "thermal":
        return np.full(np.shape(t_cap), det.cfg.thermal_time_constant_ms * 1e-3)
    return np.minimum(det.integration_time_s(det.rate_from_radiance(La_b)), t_cap)


def snr(p: Parts) -> np.ndarray:
    """Single-look SNR of the brightest pixel at each range (signal over noise and clutter; negative when darker)."""
    s = p.sensor
    rms, gfrac, pe, edge_on = p.clutter
    dI = excess_nu(p.I_nu, p.tau, p.A_hid, p.L_beyond)
    if s.det.cfg.kind == "thermal":
        return thermal_point_snr(s.det, p.F, band_power_w(p.grid, s.det.S, dI, p.range_km, s.A_ap), p.La_b,
                                 p.bg_base, p.edge_dL, rms, gfrac, pe, edge_on, s.nfr)["snr"]
    rate_pt = signal_rate_e_s(p.grid, s.det.S, dI, p.range_km, s.A_ap, s.tau_opt)
    rb = s.det.rate_from_radiance(p.La_b)
    t = np.minimum(s.det.integration_time_s(rb), s.t_cap)
    dN = p.F * rate_pt * t
    nb = s.det.noise(rb * t + dN, t, s.nfr)
    sig_c0 = rms * gfrac * s.det.rate_from_radiance(p.bg_base) * t
    sig_e = gfrac * np.sqrt(pe * (1.0 - pe)) * s.det.rate_from_radiance(p.edge_dL) * t if edge_on else np.zeros_like(t)
    return dN / np.hypot(nb.total, np.hypot(sig_c0, sig_e))


def pd(p: Parts) -> np.ndarray:
    """Confirmed Pd at each range (M of N, with the source's log-normal fluctuation)."""
    k, m, n, looks_ok = p.threshold
    if not looks_ok:
        return np.zeros(p.range_km.size)
    return pd_fluctuating(snr(p), k, m, n, p.sigma_fl)


_FIELDS = {"source": ("I_nu", "A_hid", "sigma_fl"), "transmission": ("tau",), "background": ("La_b", "L_beyond", "bg_base", "edge_dL"),
           "blur": ("F",), "sensor": ("sensor",), "clutter": ("clutter",), "threshold": ("threshold",)}


def swap(base: Parts, donor: Parts, stage: str) -> Parts:
    """``base`` with one stage's quantities taken from ``donor``."""
    return replace(base, **{f: getattr(donor, f) for f in _FIELDS[stage]})


def _same(x, y) -> bool:
    if isinstance(x, Sensor):
        return (_det_signature(x.det) == _det_signature(y.det) and np.array_equal(x.det.S, y.det.S) and x.A_ap == y.A_ap
                and x.tau_opt == y.tau_opt and np.array_equal(x.t_cap, y.t_cap) and x.nfr == y.nfr)
    if isinstance(x, tuple):
        return len(x) == len(y) and all(_same(a, b) for a, b in zip(x, y))
    if isinstance(x, np.ndarray) or isinstance(y, np.ndarray):
        x, y = np.asarray(x), np.asarray(y)
        return x.shape == y.shape and np.array_equal(x, y)
    return x == y


def _stage_changed(a: Parts, b: Parts, stage: str) -> bool:
    return not all(_same(getattr(a, f), getattr(b, f)) for f in _FIELDS[stage])


def attribute(old: IrstConfig, new: IrstConfig, *, ranges_km=None, detail_km: float | None = None, cancel=None) -> dict:
    """Split the change in range at Pd 0.9 (or detail-range SNR over threshold, dB) from ``old`` to ``new`` by stage.

    Same result format as :func:`irsense.attribution.attribute`.
    """
    R = engine.default_ranges(to_imager_config(new)) if ranges_km is None else np.atleast_1d(np.asarray(ranges_km, float))
    for c in (old, new):                                   # keep ranges with a line of sight in both
        cfg = to_imager_config(c)
        paths, _ = engine.path_stage(cfg, engine.atmos_stage(cfg)[0], R, cancel)
        R = R[_scalar_ok(paths)]
        if R.size == 0:
            break
    if R.size < 2:
        return dict(separable=False, reason="fewer than two ranges with a line of sight", stages=[])
    a, b = parts(old, R, cancel=cancel), parts(new, R, cancel=cancel)
    engine._check(cancel)
    Rd = float(detail_km) if detail_km is not None else float(np.sqrt(R[0] * R[-1]))
    j = int(np.argmin(np.abs(np.log(R / Rd))))

    def pd90(p):
        return engine.range_at_pd(R, pd(p), 0.9)

    def snr_db(p):
        return float(20 * np.log10(max(abs(float(snr(p)[j])), 1e-6) / p.threshold[0]))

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
    return dict(separable=True, metric=metric, unit=unit, old=float(m["old"]), new=float(m["new"]), total=float(total),
                stages=stages, interaction=float(total - sum(x["effect"] for x in stages)), range_km=float(R[j]))
