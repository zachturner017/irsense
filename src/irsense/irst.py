"""IRST page physics: a grey-body point source, searched over many frames at a stated false-alarm rate.

Chain (every step is a formula a reader can check by hand; docs/THEORY.md "IRST point-source chain"):

1. Intensity  I(nu) = eps A B(nu, T)                                  [W sr^-1 (cm^-1)^-1]
2. Aperture irradiance  E(nu) = I(nu) tau(nu, R) / R^2                (inverse-square law, Beer-Lambert)
3. Electrons per frame  S = F t A_ap tau_opt Int S_det(nu) E(nu) / (h c nu) dnu,
   with A_ap = pi D^2 (1 - eps_obs^2) / 4 and F the fraction of the point-source energy the brightest pixel
   collects (PSF x pixel x phase; Fried-parameter turbulence blur included).
4. Noise  sigma^2 = sigma_noise^2 + sigma_clutter^2: the imager's photon noise budget (shot, dark, read, quantisation,
   fixed pattern) for the background pixel, plus structured clutter that frame averaging cannot reduce.
5. Single-look  Pd1 = Q(k - SNR),  k = Q^-1(Pfa);  SNR = S / sigma.
6. M-of-N confirmation  P = sum_{j=M..N} C(N,j) p^j (1-p)^(N-j)  applied to Pd1 (for Pd) and Pfa (for false alarms).
7. False-alarm rate  = Npix x (frame_rate / frames_per_look) x P_MN(Pfa); the per-look Pfa is solved from the allowed rate.

The background (sky, or ground when the sensor looks down past the source), the paths and the detector come from the
same engine stages as the imager, driven by an internal imager Config built from the IRST configuration; the imager
page and its results are unaffected.  Clutter is the imager's parametric model with an angular correlation length.
Not modelled here: scanning/search timing, cloud and sea backgrounds, target fluctuation, heavy-tailed noise.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import binom, norm

from . import atmosphere as atm
from . import propagation as pp
from . import scene as sc
from . import engine
from .clutter import filtered_fraction
from .config import Config
from .detector import Detector
from .irst_config import IrstConfig
from .optics import Optics
from .radiometry import planck_nu, to_photons
from .sensor import _freq_grid

FAR_FACTORS = (0.01, 0.1, 1.0, 10.0, 100.0)       # false-alarm rates shown around the chosen one
FAR_SWEEP = np.geomspace(1e-3, 1e3, 13)            # false-alarm rates for the range-vs-FAR curve
SOURCE_SIZE_M = 0.01                               # the internal imager target is a placeholder; the source is a point


# ----------------------------------------------------------------------------- internal imager config
def to_imager_config(icfg: IrstConfig, ranges_km=None) -> Config:
    """The imager Config that supplies atmosphere, paths, detector and optics to the IRST chain."""
    g, d = icfg.geometry, icfg.to_dict()
    cfg = dict(
        name=icfg.name, band=d["band"], atmosphere=d["atmosphere"], site=d["site"], optics=d["optics"], detector=d["detector"],
        platform=dict(altitude_agl_m=g.sensor_altitude_m, mode="fixed_altitude", los_azimuth_deg=g.los_azimuth_deg,
                      ranges=dict(start_km=g.range_start_km, stop_km=g.range_stop_km, num=g.range_num, log=True)),
        scene=dict(target=dict(length_m=SOURCE_SIZE_M, width_m=SOURCE_SIZE_M, height_m=SOURCE_SIZE_M,
                               altitude_agl_m=g.source_altitude_m)),
        processing=dict(frames_integrated=icfg.detection.frames_integrated, phase_mode=icfg.detection.phase_mode))
    return Config.from_dict(cfg)


# ----------------------------------------------------------------------------- point-source sampling
def point_pixel_fraction(ifov: float, otf_radial, *, active_width: float = 1.0, smear_rad: float = 0.0,
                         phase_mode: str = "mean") -> float:
    """Fraction of a point source's energy collected by the brightest pixel's active area.

    The point image (inverse transform of the system OTF, optics only) is sampled on a lattice with 5 samples per pixel;
    the energy in a pixel is the sum of the samples inside its active window (width ``active_width`` x pixel, edge samples
    weighted by the part inside).  The 5 x 5 source positions on the lattice are all inside a pixel (none sits on an edge)
    and are averaged ('mean') or the worst/best one is taken.  With a fully active pixel and a blur much smaller than the
    pixel the fraction tends to 1: the point is always inside some pixel.
    """
    os_, N = 5, 160
    dx = ifov / os_
    f, radii, inverse, _c = _freq_grid(N, dx)
    otf = np.asarray(otf_radial(radii))[inverse] * np.abs(np.sinc(f * smear_rad))[None, :]
    psf = np.fft.ifft2(otf).real                      # unit point source at sample 0; sums to 1
    width = active_width * os_                        # active window width in samples
    k = np.arange(-int(np.ceil(width / 2)), int(np.ceil(width / 2)) + 1)
    w = np.zeros(N)
    w[k % N] = np.clip(width / 2 - np.abs(k) + 0.5, 0.0, 1.0)
    Wf = np.fft.fft(w).real
    box = np.fft.ifft2(np.fft.fft2(psf) * Wf[None, :] * Wf[:, None]).real     # energy in the window centred on each sample
    peaks = np.array([box[a::os_, b::os_].max() for a in range(os_) for b in range(os_)])
    peaks = np.clip(peaks, 0.0, 1.0)
    return float({"mean": peaks.mean(), "worst": peaks.min(), "best": peaks.max()}[phase_mode])


# ----------------------------------------------------------------------------- detection statistics
def mofn(p, m: int, n: int):
    """P(at least m of n independent looks fire), each with probability p (closed form: binomial tail)."""
    return binom.sf(m - 1, n, p)


def solve_looks_pfa(target_mofn_pfa: float, m: int, n: int) -> float:
    """The per-look false-alarm probability whose M-of-N confirmed probability equals ``target_mofn_pfa`` (bisection)."""
    if target_mofn_pfa >= 1.0:
        return 0.5
    lo, hi = -300.0, np.log10(0.5)                   # log10 of the per-look probability; mofn is increasing in p
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if mofn(10.0 ** mid, m, n) > target_mofn_pfa:
            hi = mid
        else:
            lo = mid
    return float(10.0 ** (0.5 * (lo + hi)))


def threshold_sigma(far_per_hour: float, npix: int, looks_per_s: float, m: int, n: int) -> tuple[float, float]:
    """(per-look Pfa, threshold in sigma) that give ``far_per_hour`` false alarms per hour over ``npix`` pixels."""
    target = (far_per_hour / 3600.0) / (npix * looks_per_s)
    pfa = solve_looks_pfa(target, m, n)
    return pfa, float(norm.isf(pfa))


def pd_confirmed(snr, k: float, m: int, n: int):
    """Confirmed probability of detection for single-look SNR ``snr`` and threshold ``k`` (sigma)."""
    return mofn(norm.sf(k - np.asarray(snr, float)), m, n)


def false_alarm_rate_per_hour(pfa_look: float, npix: int, looks_per_s: float, m: int, n: int) -> float:
    return 3600.0 * npix * looks_per_s * float(mofn(pfa_look, m, n))


# ----------------------------------------------------------------------------- intensity and signal
def intensity_nu(grid_nu: np.ndarray, T_k: float, area_m2: float, emissivity: float) -> np.ndarray:
    """Grey-body spectral intensity [W sr^-1 (cm^-1)^-1]: eps A B(nu, T)."""
    return emissivity * area_m2 * planck_nu(grid_nu, T_k)


def aperture_area_m2(D_m: float, obscuration: float) -> float:
    return float(np.pi * D_m ** 2 / 4.0 * (1.0 - obscuration ** 2))


def signal_rate_e_s(grid, S_det: np.ndarray, I_nu: np.ndarray, tau: np.ndarray, R_km, A_ap: float, tau_opt: float):
    """Photoelectron rate [e-/s] at the aperture for a point source before the PSF fraction.

    E = I tau / R^2 is the aperture irradiance (inverse-square law); photons are E/(h c nu); the detector response
    S_det includes the filter and the QE.  ``tau`` has shape (n_range, n_nu); ``R_km`` is (n_range,).
    """
    R_m = np.asarray(R_km, float) * 1e3
    E = I_nu[None, :] * tau / R_m[:, None] ** 2
    return A_ap * tau_opt * grid.integrate(to_photons(E, grid.nu) * S_det[None, :])


# ----------------------------------------------------------------------------- evaluation
def _band_idx(grid, lam_lo, lam_hi):
    lam = grid.lam_um
    return (lam >= lam_lo - 0.6) & (lam <= lam_hi + 0.6)


_KEY_MAP = {"platform.altitude_agl_m": "geometry.sensor_altitude_m", "platform.ranges.start_km": "geometry.range_start_km",
            "platform.ranges.stop_km": "geometry.range_stop_km", "scene.target.altitude_agl_m": "geometry.source_altitude_m",
            "platform.los_azimuth_deg": "geometry.los_azimuth_deg"}


def _irst_notices(notices: list[dict]) -> list[dict]:
    """The imager's validity notices, with keys renamed to this page's controls.  The airborne-target notice is about
    the imager's thermal skin model, which this page does not use, so it is dropped."""
    out = []
    for n in notices:
        if n.get("module", "").startswith("engine.py (airborne"):
            continue
        keys = [_KEY_MAP.get(k, k) for k in n["keys"]]
        keys = [k for k in keys if k.split(".")[0] in ("geometry", "band", "atmosphere", "site", "optics", "detector")]
        if keys:
            out.append({**n, "keys": keys})
    return out


def evaluate(icfg: IrstConfig, ranges_km=None, *, detail_range_km: float | None = None, cancel=None) -> dict:
    cfg = to_imager_config(icfg)
    ranges = engine.default_ranges(cfg) if ranges_km is None else np.atleast_1d(np.asarray(ranges_km, float))
    atmos, _ = engine.atmos_stage(cfg)
    paths, _hits = engine.path_stage(cfg, atmos, ranges, cancel)
    g = atmos.grid
    opt = Optics(cfg.optics, cfg.detector.pitch_um)
    det = Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    lam_s, lam_w = engine.effective_wavelengths(g, det)
    src, det_cfg, cl = icfg.source, icfg.detection, icfg.clutter
    nfr = det_cfg.frames_integrated
    cols, rows = cfg.detector.format_px
    npix = int(cols) * int(rows)
    looks_s = det_cfg.frame_rate_hz / nfr
    n = len(ranges)
    keys = ("elevation_deg", "tau_band", "irradiance_w_m2", "signal_e", "frac", "t_int_ms", "bg_e", "sigma_noise",
            "sigma_clutter", "snr", "scr", "sigma_shot", "sigma_dark", "sigma_read", "sigma_fpn", "sigma_quant")
    out = {k: np.full(n, np.nan) for k in keys}
    idx = np.array([i for i, p in enumerate(paths) if p.valid], int)
    I_nu = intensity_nu(g.nu, src.temperature_k, src.area_m2, src.emissivity)
    fom = engine.sensor_figures_of_merit(cfg, det, opt)
    A_ap = aperture_area_m2(cfg.optics.aperture_diameter_m, cfg.optics.obscuration_ratio)
    spectra = None
    if idx.size:
        R = ranges[idx]
        dep = np.array([paths[i].depression_deg for i in idx])
        tau = np.stack([paths[i].tau for i in idx])
        kinds = [paths[i].bg_kind for i in idx]
        Lb = np.zeros_like(tau)
        if any(k != "sky" for k in kinds):                              # the ground behind the source
            thermal, _ = engine.thermal_stage(cfg)
            T_bg, _T_tg = thermal.temperatures(cfg, atmos.hour)
            for j, d in enumerate(dep):
                if kinds[j] != "sky":
                    Lb[j] = sc.surface_leaving_radiance(g, thermal.bg, T_bg, atmos.illumination(d), d)
        La_b, bg_base, _surf = engine.background_apparent([paths[i] for i in idx], Lb)
        rate_pt = signal_rate_e_s(g, det.S, I_nu, tau, R, A_ap, cfg.optics.transmission)
        rb = det.rate_from_radiance(La_b)
        t = det.integration_time_s(rb)
        r0s = [[pp.fried_from_integral(paths[i].turb_integral, lam) for lam in lam_s] for i in idx]
        active = np.sqrt(cfg.detector.fill_factor)
        F = np.empty(idx.size)
        gfrac = np.zeros(idx.size)
        for j in range(idx.size):
            engine._check(cancel)
            def radial(nu, r0=r0s[j]):
                return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=0.0, pixel_active=1.0, include_pixel=False)
            F[j] = point_pixel_fraction(opt.ifov, radial, active_width=active,
                                        smear_rad=cfg.optics.los_rate_urad_s * 1e-6 * t[j], phase_mode=det_cfg.phase_mode)
            if cl.clutter_rms_fraction > 0:
                def mtf_c(nu, r0=r0s[j], te=float(t[j])):
                    return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=te, pixel_active=active)
                gfrac[j] = filtered_fraction(cl.clutter_corr_mrad * 1e-3, cl.clutter_exponent, mtf_c, opt.ifov,
                                             0.5 * cl.clutter_window_px * opt.ifov)
        dN = F * rate_pt * t
        Nb = rb * t
        nb = det.noise(Nb + dN, t, nfr)
        sig_c = cl.clutter_rms_fraction * gfrac * det.rate_from_radiance(bg_base) * t
        sigma = np.hypot(nb.total, sig_c)
        w = det.S * to_photons(I_nu, g.nu)
        out["elevation_deg"][idx] = -dep
        out["tau_band"][idx] = g.integrate(det.S * tau * I_nu[None, :]) / np.maximum(g.integrate(det.S * I_nu), 1e-300)
        out["irradiance_w_m2"][idx] = g.integrate(I_nu[None, :] * tau, axis=-1) / (R * 1e3) ** 2
        out["signal_e"][idx], out["frac"][idx], out["t_int_ms"][idx], out["bg_e"][idx] = dN, F, t * 1e3, Nb
        out["sigma_noise"][idx], out["sigma_clutter"][idx] = nb.total, sig_c
        out["sigma_shot"][idx], out["sigma_dark"][idx], out["sigma_read"][idx] = nb.shot, nb.dark_shot, nb.read
        out["sigma_fpn"][idx], out["sigma_quant"][idx] = nb.fpn, nb.quant
        out["snr"][idx] = dN / sigma
        out["scr"][idx] = np.where(sig_c > 0, dN / np.maximum(sig_c, 1e-300), np.nan)
        # spectra at the detail range
        rd = detail_range_km if detail_range_km is not None else float(np.sqrt(ranges[0] * ranges[-1]))
        j = int(np.argmin(np.abs(np.log(R / rd)))) if R.size else 0
        sel = _band_idx(g, cfg.band.lambda_min_um, cfg.band.lambda_max_um)
        order = np.argsort(g.lam_um[sel])
        spectra = dict(range_km=float(R[j]), lam_um=g.lam_um[sel][order], intensity_w_sr_per_um=(I_nu * g.nu ** 2 * 1e-4)[sel][order],
                       tau=tau[j][sel][order], response=det.S[sel][order])
    snr = out["snr"]
    # Pd at several false-alarm rates and the range-vs-FAR curve
    far0 = det_cfg.false_alarms_per_hour
    m, nn = det_cfg.confirm_m, det_cfg.confirm_n
    def curves(far):
        pfa, k = threshold_sigma(far, npix, looks_s, m, nn)
        return pfa, k, pd_confirmed(np.nan_to_num(snr, nan=-50.0), k, m, nn)
    pfa0, k0, pd0 = curves(far0)
    pd0 = np.where(np.isfinite(snr), pd0, np.nan)
    pd_far = []
    for fac in FAR_FACTORS:
        far = far0 * fac
        if not (1e-6 <= far <= 1e6):
            continue
        pfa, k, pdv = curves(far)
        pd_far.append(dict(far_per_hour=far, pfa_look=pfa, threshold_sigma=k, pd=np.where(np.isfinite(snr), pdv, np.nan)))
    r_far = []
    for far in FAR_SWEEP:
        _pfa, k, pdv = curves(float(far))
        pdv = np.where(np.isfinite(snr), pdv, np.nan)
        r_far.append(dict(far_per_hour=float(far), r50=engine.range_at_pd(ranges, pdv, 0.5), r90=engine.range_at_pd(ranges, pdv, 0.9)))
    head = dict(r50=engine.range_at_pd(ranges, pd0, 0.5), r90=engine.range_at_pd(ranges, pd0, 0.9),
                pfa_look=pfa0, threshold_sigma=k0, looks_per_s=looks_s, n_pixels=npix,
                far_check_per_hour=false_alarm_rate_per_hour(pfa0, npix, looks_s, m, nn),
                snr_max=float(np.nanmax(snr)) if np.isfinite(snr).any() else None,
                ifov_urad=fom["ifov_urad"], fov_deg=[float(cols) * opt.ifov * 180 / np.pi, float(rows) * opt.ifov * 180 / np.pi],
                sun_el_deg=atmos.sun_el, background=sorted({p.bg_kind for p in paths if p.valid}))
    from . import validity
    notices = _irst_notices(validity.check(cfg))
    notices += [dict(level="amber", label="assumption", keys=["clutter.clutter_rms_fraction"], module="clutter.py (parametric clutter)",
                     reason="Clutter parameters are assumptions; no sky or cloud statistics were measured or compared."),
                dict(level="amber", label="assumption", keys=["detection.false_alarms_per_hour"], module="irst.py (Gaussian tail)",
                     reason="The false-alarm threshold assumes Gaussian noise; real focal planes have heavier tails, so Pd is optimistic."),
                dict(level="amber", label="assumption", keys=["source.temperature_k"], module="irst.py (point source)",
                     reason="The source is a generic grey body of assumed temperature, area and emissivity, not measured data.")]
    res = dict(ranges_km=ranges, pd=pd0, pd_far=pd_far, range_vs_far=r_far, headline=head, spectra=spectra,
               confirm=dict(m=m, n=nn), notices=notices, **out)
    return engine._jsonable(res)
