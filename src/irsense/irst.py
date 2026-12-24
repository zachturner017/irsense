"""IRST page physics: a grey-body point source, searched over many frames at a stated false-alarm rate.

Chain (every step is a formula a reader can check by hand; docs/THEORY.md "IRST point-source chain"):

1. Intensity  I(nu) = eps A B(nu, T) + (1 - eps) A (E_sky + E_sun) / pi    [W sr^-1 (cm^-1)^-1]
2. Excess irradiance  E(nu) = [I(nu) - A L_beyond(nu)] tau(nu, R) / R^2   (inverse-square law, Beer-Lambert), with L_beyond the
   radiance arriving at the source from beyond it: an opaque source hides that light
3. Electrons per frame  S = F t A_ap tau_opt Int S_det(nu) E(nu) / (h c nu) dnu   (negative: darker than the background),
   with A_ap = pi D^2 (1 - eps_obs^2) / 4 and F the fraction of the point-source energy the brightest pixel
   collects (PSF x pixel x phase; Fried-parameter turbulence blur included).
4. Noise  sigma^2 = sigma_noise^2 + sigma_clutter^2: the imager's photon noise budget (shot, dark, read, quantisation,
   fixed pattern) for the background pixel, plus structured clutter that frame averaging cannot reduce.
5. Single-look  Pd1 = Q(k - |SNR|),  k = Q^-1(Pfa / 2);  SNR = S / sigma.  A source darker than its background is found
   as well as a brighter one (both signs are tested, so each gets half of the false alarms), as on the imager page.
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

import dataclasses as dc

from . import atmosphere as atm
from . import readout as ro_model
from . import propagation as pp
from . import scene as sc
from . import engine
from .bands import BAND_PRESETS
from .cache import stable_hash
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
PSF_OS, PSF_N = 5, 160           # point-image lattice: samples per pixel, tile size in samples


def point_energy_box(ifov: float, otf_radial, *, active_width: float = 1.0, smear_rad: float = 0.0) -> np.ndarray:
    """Energy of a unit point source that falls in the active window centred on each lattice sample.

    The point image (inverse transform of the system OTF, optics only) is sampled on a lattice with ``PSF_OS`` samples per
    pixel; the energy in a pixel is the sum of the samples inside its active window (width ``active_width`` x pixel, edge samples
    weighted by the part inside).  Element [j, i] is the energy collected by a pixel whose centre is lattice sample (j, i) when
    the source sits on sample (0, 0).
    """
    os_, N = PSF_OS, PSF_N
    dx = ifov / os_
    f, radii, inverse, _c = _freq_grid(N, dx)
    otf = np.asarray(otf_radial(radii))[inverse] * np.abs(np.sinc(f * smear_rad))[None, :]
    psf = np.fft.ifft2(otf).real                      # unit point source at sample 0; sums to 1
    width = active_width * os_                        # active window width in samples
    k = np.arange(-int(np.ceil(width / 2)), int(np.ceil(width / 2)) + 1)
    w = np.zeros(N)
    w[k % N] = np.clip(width / 2 - np.abs(k) + 0.5, 0.0, 1.0)
    Wf = np.fft.fft(w).real
    return np.fft.ifft2(np.fft.fft2(psf) * Wf[None, :] * Wf[:, None]).real


def point_pixel_fraction(ifov: float, otf_radial, *, active_width: float = 1.0, smear_rad: float = 0.0,
                         phase_mode: str = "mean") -> float:
    """Fraction of a point source's energy collected by the brightest pixel's active area.

    The 5 x 5 source positions on the lattice (see :func:`point_energy_box`) are all inside a pixel (none sits on an edge) and are
    averaged ('mean') or the worst/best one is taken.  With a fully active pixel and a blur much smaller than the pixel the fraction
    tends to 1: the point is always inside some pixel.
    """
    box = point_energy_box(ifov, otf_radial, active_width=active_width, smear_rad=smear_rad)
    os_ = PSF_OS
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
    """(per-look Pfa, two-sided threshold in sigma) that give ``far_per_hour`` false alarms per hour over ``npix`` pixels."""
    target = (far_per_hour / 3600.0) / (npix * looks_per_s)
    pfa = solve_looks_pfa(target, m, n)
    return pfa, float(norm.isf(pfa / 2.0))


def pd_confirmed(snr, k: float, m: int, n: int):
    """Confirmed probability of detection for single-look SNR ``snr`` (either sign) and threshold ``k`` (sigma)."""
    return mofn(norm.sf(k - np.abs(np.asarray(snr, float))), m, n)


def false_alarm_rate_per_hour(pfa_look: float, npix: int, looks_per_s: float, m: int, n: int) -> float:
    return 3600.0 * npix * looks_per_s * float(mofn(pfa_look, m, n))


def pd_fluctuating(snr, k: float, m: int, n: int, sigma_ln: float, order: int = 48):
    """Confirmed Pd when the signal is multiplied by a log-normal factor x with E[x] = 1 and sd(ln x) = ``sigma_ln``.

    The factor scales the light the source adds and the light it hides together, as a changing projected area would.

    One draw of x per dwell (all n looks of a window share it), so the average is over the whole M-of-N probability:
    Pd = E_x[ P_MN(Q(k - x SNR)) ], evaluated by Gauss-Hermite quadrature.  ``sigma_ln = 0`` is the steady source.
    """
    snr = np.asarray(snr, float)
    if sigma_ln <= 0:
        return pd_confirmed(snr, k, m, n)
    z, w = np.polynomial.hermite.hermgauss(order)
    x = np.exp(-0.5 * sigma_ln ** 2 + np.sqrt(2.0) * sigma_ln * z)             # E[x] = 1
    pd = pd_confirmed(snr[..., None] * x, k, m, n)
    return (pd * w).sum(axis=-1) / np.sqrt(np.pi)


def cumulative_pd(pd_scan, scans: int):
    """Probability of at least one confirmed detection in ``scans`` independent scans."""
    return 1.0 - (1.0 - np.asarray(pd_scan, float)) ** scans


# ----------------------------------------------------------------------------- readout
def readout_state(icfg: IrstConfig) -> tuple[IrstConfig, dict]:
    """The config as the focal plane can run it (E2, :mod:`irsense.readout`): the frame rate clamped by the readout and,
    with a window, only the rows read in the format (so the field of view and pixel count shrink with it). With the
    readout off and no window it is ``icfg`` itself, so nothing moves."""
    r = icfg.readout
    cols, rows = (int(v) for v in icfg.detector.format_px)
    info = ro_model.apply(icfg.detection.frame_rate_hz, rows, cols, r.mode, int(r.outputs), r.pixel_clock_mhz, int(r.window_rows))
    if r.mode == "off" and not r.window_rows:
        return icfg, info
    new = dc.replace(icfg, detection=dc.replace(icfg.detection, frame_rate_hz=info["frame_rate_hz"]),
                     detector=dc.replace(icfg.detector, format_px=[cols, info["rows_used"]]))
    return new, info


# ----------------------------------------------------------------------------- scan and search
def scan_timing(icfg: IrstConfig, fov_deg: tuple[float, float], ifov_rad: float) -> dict:
    """Dwell, revisit and smear limit of the search pattern (all closed-form).

    staring: one tile, the window of N looks takes N N_avg / f seconds.
    step_stare: tiles = ceil of the field of regard over FOV (1 - overlap) in each axis; each tile costs the window time
      plus the settle time; revisit = tiles x that.
    panoramic: a point source is in the field of view for FOV_az / rate seconds, which holds floor(t f / N_avg) looks;
      bars = ceil(for_el / (FOV_el (1 - overlap))); revisit = bars x for_az / rate.  The image moves rate x t_int during an
      integration, so t_int <= smear_limit x IFOV / rate.
    """
    sc_, det = icfg.scan, icfg.detection
    nfr, fps, n = det.frames_integrated, det.frame_rate_hz, det.confirm_n
    window_s = n * nfr / fps
    out = dict(mode=sc_.mode, fov_deg=list(fov_deg), window_s=window_s, looks_available=n, n_eff=n, t_smear_s=None,
               n_az=1, n_el=1, dwell_s=window_s, revisit_s=window_s, for_az_deg=fov_deg[0], for_el_deg=fov_deg[1])
    if sc_.mode == "staring":
        return out
    ov = 1.0 - sc_.overlap_fraction
    out["for_az_deg"], out["for_el_deg"] = sc_.for_az_deg, sc_.for_el_deg
    n_el = max(1, int(np.ceil(max(sc_.for_el_deg - fov_deg[1], 0.0) / (fov_deg[1] * ov) - 1e-9)) + 1)
    out["n_el"] = n_el
    if sc_.mode == "step_stare":
        n_az = max(1, int(np.ceil(max(sc_.for_az_deg - fov_deg[0], 0.0) / (fov_deg[0] * ov) - 1e-9)) + 1)
        out.update(n_az=n_az, dwell_s=window_s, revisit_s=n_az * n_el * (window_s + sc_.step_settle_s))
        return out
    rate = sc_.scan_rate_deg_s
    t_dwell = fov_deg[0] / rate
    looks = int(np.floor(t_dwell * fps / nfr + 1e-9))
    out.update(dwell_s=t_dwell, looks_available=looks, n_eff=min(n, looks), revisit_s=n_el * sc_.for_az_deg / rate,
               t_smear_s=sc_.smear_limit_px * ifov_rad / np.radians(rate), n_az=max(1, int(np.ceil(sc_.for_az_deg / (fov_deg[0] * ov)))))
    return out


def angular_separation_deg(az1, el1, az2, el2):
    a1, e1, a2, e2 = (np.radians(np.asarray(v, float)) for v in (az1, el1, az2, el2))
    c = np.sin(e1) * np.sin(e2) + np.cos(e1) * np.cos(e2) * np.cos(a1 - a2)
    return np.degrees(np.arccos(np.clip(c, -1.0, 1.0)))


def sun_separation_deg(sun_az: float, sun_el: float, az0: float, el0: float, d_az: float, d_el: float) -> float:
    """Smallest angle between the sun and the rectangle of half-widths (d_az/2, d_el/2) around (az0, el0)."""
    az = az0 + np.linspace(-d_az / 2, d_az / 2, 121)
    el = np.clip(el0 + np.linspace(-d_el / 2, d_el / 2, 41), -90, 90)
    A, E = np.meshgrid(az, el)
    return float(angular_separation_deg(A, E, sun_az, sun_el).min())


# ----------------------------------------------------------------------------- sea glint
def fresnel_unpolarised(cos_i: float, n: float = 1.33) -> float:
    """Fresnel reflectance of a smooth surface of refractive index ``n`` for unpolarised light at incidence cos_i."""
    sin_t = np.sqrt(max(1.0 - cos_i ** 2, 0.0)) / n
    cos_t = np.sqrt(max(1.0 - sin_t ** 2, 0.0))
    rs = (cos_i - n * cos_t) / (cos_i + n * cos_t)
    rp = (n * cos_i - cos_t) / (n * cos_i + cos_t)
    return float(0.5 * (rs ** 2 + rp ** 2))


def cox_munk_glint_factor(sun_el_deg: float, sun_az_deg: float, view_el_deg: float, view_az_deg: float, wind_ms: float) -> float:
    """Dimensionless glint factor G so that the glint radiance is  L = E_n G  with E_n the solar irradiance normal to the beam.

    Cox and Munk (1954), J. Opt. Soc. Am. 44, 838: facets have an isotropic Gaussian slope distribution with mean-square slope
    sigma^2 = 0.003 + 0.00512 W (W = wind speed [m/s]), p = exp(-tan^2 beta / sigma^2) / (pi sigma^2); the facet that reflects the
    sun to the viewer is tilted by beta from the vertical with cos 2 omega = s.v, and the reflected radiance is
    L = E_n rho(omega) p / (4 cos theta_v cos^4 beta).  ``view_*`` is the direction from the surface to the sensor.
    """
    if sun_el_deg <= 0 or view_el_deg <= 0:
        return 0.0
    def vec(el, az):
        e, a = np.radians(el), np.radians(az)
        return np.array([np.cos(e) * np.sin(a), np.cos(e) * np.cos(a), np.sin(e)])
    sv, vv = vec(sun_el_deg, sun_az_deg), vec(view_el_deg, view_az_deg)
    nvec = sv + vv
    nvec = nvec / np.linalg.norm(nvec)
    cos_beta = float(nvec[2])
    if cos_beta <= 0:
        return 0.0
    tan2 = (1.0 - cos_beta ** 2) / cos_beta ** 2
    sig2 = 0.003 + 0.00512 * wind_ms
    p = np.exp(-tan2 / sig2) / (np.pi * sig2)
    cos_omega = float(np.sqrt(max((1.0 + sv @ vv) / 2.0, 0.0)))
    cos_theta_v = float(np.sin(np.radians(view_el_deg)))
    return float(fresnel_unpolarised(cos_omega) * p / (4.0 * cos_theta_v * cos_beta ** 4))


# ----------------------------------------------------------------------------- intensity and signal
def intensity_nu(grid_nu: np.ndarray, T_k: float, area_m2: float, emissivity: float) -> np.ndarray:
    """Grey-body spectral intensity [W sr^-1 (cm^-1)^-1]: eps A B(nu, T)."""
    return emissivity * area_m2 * planck_nu(grid_nu, T_k)


def source_intensity_nu(grid_nu: np.ndarray, src) -> np.ndarray:
    """The source's spectral intensity: the grey body, plus the hot-gas plume when ``source.plume`` is on (E3)."""
    I = intensity_nu(grid_nu, src.temperature_k, src.area_m2, src.emissivity)
    if src.plume:
        from . import plume
        I = I + plume.intensity_nu(grid_nu, src.plume_temperature_k, src.plume_area_m2, src.plume_co2_depth, src.plume_h2o_depth)
    return I


def reflected_intensity_nu(area_m2: float, emissivity: float, ill) -> np.ndarray:
    """Sky and sun light a grey body reflects diffusely, (1 - eps) A (E_sky + E_sun) / pi [W sr^-1 (cm^-1)^-1].

    The same ground-level illumination the imager page puts on its target (``scene.surface_leaving_radiance``)."""
    return (1.0 - emissivity) * area_m2 * (ill.E_sky + ill.E_sun_horiz) / np.pi


def hidden_area_nu(grid_nu: np.ndarray, src) -> np.ndarray:
    """Area of background the source hides at each wavenumber [m^2]: the opaque body, plus the plume times its absorptivity
    (equal to its emissivity by Kirchhoff's law, so the plume is transparent outside its bands)."""
    A = np.full(np.shape(grid_nu), float(src.area_m2))
    if src.plume:
        from . import plume
        A = A + src.plume_area_m2 * plume.emissivity(grid_nu, src.plume_temperature_k, src.plume_co2_depth, src.plume_h2o_depth)
    return A


TAU_OPAQUE = 1e-6      # below this path transmittance nothing beyond the source reaches the aperture (or matters)


def radiance_beyond(La_b: np.ndarray, paths, nu: np.ndarray, T_air_k: float) -> np.ndarray:
    """Radiance arriving at the source from beyond it, one row per path: L with La_b = L_path + tau L, i.e. the apparent
    background less the path radiance of the air in front of the source, traced back through that air.

    Where the path is opaque the quotient is only rounding error, so the air's own Planck radiance stands in; it is
    multiplied by that same vanishing transmittance."""
    tau = np.stack([p.tau for p in paths])
    beyond = np.maximum(La_b - np.stack([p.L_path for p in paths]), 0.0) / np.maximum(tau, TAU_OPAQUE)
    return np.where(tau > TAU_OPAQUE, beyond, planck_nu(nu, T_air_k)[None, :])


def excess_nu(I_nu: np.ndarray, tau: np.ndarray, A_hid: np.ndarray, L_beyond: np.ndarray) -> np.ndarray:
    """What the source adds to the scene, as apparent intensity at the aperture [W sr^-1 (cm^-1)^-1]: (I - A L_beyond) tau.

    Point-target contrast, A (L_target - L_background) seen through the path; negative when the source is darker."""
    return (I_nu[None, :] - A_hid[None, :] * L_beyond) * tau


def aperture_area_m2(D_m: float, obscuration: float) -> float:
    return float(np.pi * D_m ** 2 / 4.0 * (1.0 - obscuration ** 2))


def signal_rate_e_s(grid, S_det: np.ndarray, dI_nu: np.ndarray, R_km, A_ap: float, tau_opt: float):
    """Photoelectron rate [e-/s] a point source adds at the aperture, before the PSF fraction.

    ``dI_nu`` is the excess intensity of :func:`excess_nu`, shape (n_range, n_nu).  E = dI / R^2 is the excess aperture
    irradiance (inverse-square law); photons are E/(h c nu); the detector response S_det includes the filter and the QE.
    """
    R_m = np.asarray(R_km, float) * 1e3
    E = dI_nu / R_m[:, None] ** 2
    return A_ap * tau_opt * grid.integrate(to_photons(E, grid.nu) * S_det[None, :])


def band_power_w(grid, S_det: np.ndarray, dI_nu: np.ndarray, R_km, A_ap: float):
    """Filter-weighted power [W] a point source adds on the aperture (``dI_nu`` as in :func:`signal_rate_e_s`), before the
    optics' transmission (thermal crystals)."""
    R_m = np.asarray(R_km, float) * 1e3
    return A_ap * grid.integrate(dI_nu / R_m[:, None] ** 2 * S_det[None, :])


def thermal_point_snr(det: Detector, F, P_ap, La_b, bg_base, edge_dL, clutter_rms: float, gfrac, edge_density: float,
                      edge_on: bool, n_frames: int) -> dict:
    """SNR of an uncooled (thermal) crystal's brightest pixel, in scene radiance at the aperture (Wyrmsight Chapter 4, E4).

    A bolometer has no well, dark current or shot noise to count: its noise is the NETD, quoted at F/1 and scaled to the
    optics (``Detector.figures_of_merit``), turned into a radiance by dL/dT of the band, ``NEdL = NETD dL/dT``, and averaged
    over the frames of a look (the imager page's thermal path). The point source's share F of its aperture power P spread
    over a pixel equals an extended scene of radiance ``dL = F P / (A_pix Omega)`` (the same etendue as the photon path, so
    the optics' transmission cancels with the 1/tau in the NETD). Clutter uses the same radiance units."""
    fom = det.figures_of_merit()
    nedl = fom["NETD_mK"] * 1e-3 * fom["dL_dT"] / np.sqrt(n_frames)
    g = det.grid
    dL = F * P_ap / (det.A_pix * det.optics.omega_eff)
    sig_c0 = clutter_rms * gfrac * g.integrate(det.S * bg_base)
    sig_e = gfrac * np.sqrt(edge_density * (1.0 - edge_density)) * g.integrate(det.S * edge_dL) if edge_on else np.zeros_like(dL)
    sig_c = np.hypot(sig_c0, sig_e)
    sigma = np.hypot(nedl, sig_c)
    return dict(signal=dL, nedl=nedl, sigma=sigma, sigma_clutter=sig_c, sigma_edge=sig_e, bg=g.integrate(det.S * La_b),
                clutter_fine=clutter_rms * g.integrate(det.S * bg_base), edge_level=g.integrate(det.S * edge_dL), snr=dL / sigma)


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


def _cloud_background(cfg, atmos, g, h_s_km, dep, R, path, bcfg):
    """Apparent radiance of a cloud layer behind the source, or None when the sight line does not reach it beyond the source.

    The cloud is a grey emitter at the air temperature of its height, with emissivity eps = 1 - exp(-ratio x visible optical
    depth), plus diffuse reflection r (E_sky [+ E_sun_horiz when sunlit]) / pi with r = R_c (1 - exp(-visible depth)), plus the
    radiance from beyond the cloud that it transmits, (1 - eps - r) L_beyond with L_beyond = (Lp_space - Lp_cloud) / tau_cloud.
    Zero optical depth therefore gives exactly the clear sky.  Seen through the path to the cloud:
    L = tau_c L_cloud + Lp_c.  Returns (apparent radiance, clear-sky radiance for the same sight line).
    """
    h_c = bcfg.cloud_height_m / 1000.0
    try:
        Rc = float(atm.range_to_height(h_s_km, dep, h_c))
    except ValueError:
        return None
    if not (Rc > R * 1.0001):
        return None
    key = stable_hash(dict(k="irst_cloud_path", atmos=atmos.key, h_s=h_s_km, dep=round(float(dep), 7), Rc=round(Rc, 6)))

    def compute():
        sun = atmos.sun_el > 1
        cos_s = engine.scatter_cos(cfg, atmos, dep) if sun else None
        geom = atm.make_path(h_s_km, dep, Rc, max_ds_km=2.0, max_dz_km=0.1)
        ps = pp.integrate_path(atmos.profile, atmos.hydro, geom, atmos.grid, E_sun_z=atmos.E_sun_z if sun else None,
                               cos_theta_scatter=cos_s)
        return ps.tau_total[-1].copy(), ps.L_path[-1].copy()
    (tau_c, Lp_c), _ = engine.PATH_CACHE.get(key, compute)
    T_c = float(atmos.profile.at(h_c)[1])
    eps = 1.0 - np.exp(-bcfg.cloud_ir_ratio * bcfg.cloud_optical_depth)
    lit = (atmos.E_sky + (atmos.E_sun_horiz if bcfg.cloud_sunlit else 0.0)) / np.pi
    L_beyond = (path.bg_L_path - Lp_c) / np.maximum(tau_c, 1e-12)
    r_eff = bcfg.cloud_reflectance * (1.0 - np.exp(-bcfg.cloud_optical_depth))      # no cloud, no scattering
    L_cloud = eps * planck_nu(g.nu, T_c) + r_eff * lit + max(1.0 - eps - r_eff, 0.0) * np.maximum(L_beyond, 0.0)
    return tau_c * L_cloud + Lp_c, path.bg_L_path


def evaluate(icfg: IrstConfig, ranges_km=None, *, detail_range_km: float | None = None, cancel=None) -> dict:
    requested_fps = icfg.detection.frame_rate_hz
    icfg, ro_info = readout_state(icfg)
    cfg = to_imager_config(icfg)
    ranges = engine.default_ranges(cfg) if ranges_km is None else np.atleast_1d(np.asarray(ranges_km, float))
    atmos, _ = engine.atmos_stage(cfg)
    paths, _hits = engine.path_stage(cfg, atmos, ranges, cancel)
    g = atmos.grid
    opt = Optics(cfg.optics, cfg.detector.pitch_um)
    det = Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    lam_s, lam_w = engine.effective_wavelengths(g, det)
    src, det_cfg, cl, bcfg, scn = icfg.source, icfg.detection, icfg.clutter, icfg.background, icfg.scan
    is_thermal = cfg.detector.kind == "thermal"
    nfr = det_cfg.frames_integrated
    cols, rows = cfg.detector.format_px
    npix = int(cols) * int(rows)
    looks_s = det_cfg.frame_rate_hz / nfr
    fov_deg = (float(cols) * opt.ifov * 180 / np.pi, float(rows) * opt.ifov * 180 / np.pi)
    timing = scan_timing(icfg, fov_deg, opt.ifov)
    m, n_eff = det_cfg.confirm_m, timing["n_eff"]
    looks_ok = n_eff >= m
    sigma_fl = src.fluct_sigma if src.fluctuation == "lognormal" else 0.0
    n = len(ranges)
    keys = ("elevation_deg", "tau_band", "irradiance_w_m2", "signal_e", "frac", "t_int_ms", "bg_e", "sigma_noise",
            "sigma_clutter", "snr", "scr", "sigma_shot", "sigma_dark", "sigma_read", "sigma_fpn", "sigma_quant", "sigma_edge", "clutter_fine_e", "edge_level_e",
            "well_fill", "well_fill_bg")
    out = {k: np.full(n, np.nan) for k in keys}
    idx = np.array([i for i, p in enumerate(paths) if p.valid], int)
    I_nu = source_intensity_nu(g.nu, src) + reflected_intensity_nu(src.area_m2, src.emissivity, atmos.illumination(0.0))
    fom = engine.sensor_figures_of_merit(cfg, det, opt)
    A_ap = aperture_area_m2(cfg.optics.aperture_diameter_m, cfg.optics.obscuration_ratio)
    spectra, bg_labels, t_capped = None, set(), False
    h_s_km = icfg.geometry.sensor_altitude_m / 1000.0
    if idx.size:
        R = ranges[idx]
        dep = np.array([paths[i].depression_deg for i in idx])
        tau = np.stack([paths[i].tau for i in idx])
        kinds = [paths[i].bg_kind for i in idx]
        Lb = np.zeros_like(tau)
        if any(k != "sky" for k in kinds):                              # the surface behind (or under) the source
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
        La_b, bg_base, _surf = engine.background_apparent([paths[i] for i in idx], Lb)
        edge_dL = np.zeros_like(La_b)
        for j, k in enumerate(kinds):
            if k != "sky":
                bg_labels.add("sea" if bcfg.kind == "sea" else ("ground" if k == "ground" else "surface"))
            elif bcfg.kind == "cloud":
                cb = _cloud_background(cfg, atmos, g, h_s_km, dep[j], R[j], paths[idx[j]], bcfg)
                if cb is None:
                    bg_labels.add("sky")
                else:
                    La_b[j], clear = cb
                    bg_base[j] = La_b[j]
                    edge_dL[j] = np.abs(La_b[j] - clear)
                    bg_labels.add("cloud")
            else:
                bg_labels.add("sky")
        dI = excess_nu(I_nu, tau, hidden_area_nu(g.nu, src), radiance_beyond(La_b, [paths[i] for i in idx], g.nu, atmos.T_air))
        scan_rate_rad = np.radians(scn.scan_rate_deg_s) if scn.mode == "panoramic" else 0.0
        if is_thermal:      # a bolometer does not integrate to a well; its time constant sets the smear (E4)
            t = np.full(idx.size, cfg.detector.thermal_time_constant_ms * 1e-3)
        else:
            rate_pt = signal_rate_e_s(g, det.S, dI, R, A_ap, cfg.optics.transmission)
            rb = det.rate_from_radiance(La_b)
            t_auto = det.integration_time_s(rb)
            t = np.minimum(t_auto, ro_info["t_int_cap_s"])      # no longer than the frame period (less the readout when integrate-then-read)
            if scn.mode == "panoramic":
                t = np.minimum(t, timing["t_smear_s"])
            t_capped = bool(np.any(t < t_auto * (1 - 1e-9)))
        r0s = [[pp.fried_from_integral(paths[i].turb_integral, lam) for lam in lam_s] for i in idx]
        active = np.sqrt(cfg.detector.fill_factor)
        F = np.empty(idx.size)
        gfrac = np.zeros(idx.size)
        edge_on = bcfg.kind == "cloud" and bcfg.cloud_edge_density > 0 and bool(np.any(edge_dL > 0))
        for j in range(idx.size):
            engine._check(cancel)
            def radial(nu, r0=r0s[j]):
                return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=0.0, pixel_active=1.0, include_pixel=False)
            F[j] = point_pixel_fraction(opt.ifov, radial, active_width=active,
                                        smear_rad=(cfg.optics.los_rate_urad_s * 1e-6 + scan_rate_rad) * t[j], phase_mode=det_cfg.phase_mode)
            if cl.clutter_rms_fraction > 0 or edge_on:
                def mtf_c(nu, r0=r0s[j], te=float(t[j])):
                    return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=te, pixel_active=active)
                gfrac[j] = filtered_fraction(cl.clutter_corr_mrad * 1e-3, cl.clutter_exponent, mtf_c, opt.ifov,
                                             0.5 * cl.clutter_window_px * opt.ifov)
        out["elevation_deg"][idx] = -dep
        out["tau_band"][idx] = g.integrate(det.S * tau * I_nu[None, :]) / np.maximum(g.integrate(det.S * I_nu), 1e-300)
        out["irradiance_w_m2"][idx] = g.integrate(I_nu[None, :] * tau, axis=-1) / (R * 1e3) ** 2
        out["frac"][idx] = F
        if is_thermal:      # signal, noise and clutter in scene radiance (W m⁻² sr⁻¹ in band), not electrons (E4)
            th = thermal_point_snr(det, F, band_power_w(g, det.S, dI, R, A_ap), La_b, bg_base, edge_dL,
                                   cl.clutter_rms_fraction, gfrac, bcfg.cloud_edge_density, edge_on, nfr)
            out["signal_e"][idx], out["bg_e"][idx], out["sigma_noise"][idx] = th["signal"], th["bg"], th["nedl"]
            out["sigma_clutter"][idx], out["sigma_edge"][idx], out["snr"][idx] = th["sigma_clutter"], th["sigma_edge"], th["snr"]
            out["scr"][idx] = np.where(th["sigma_clutter"] > 0, th["signal"] / np.maximum(th["sigma_clutter"], 1e-300), np.nan)
            out["clutter_fine_e"][idx], out["edge_level_e"][idx] = th["clutter_fine"], th["edge_level"]
        else:
            dN = F * rate_pt * t
            Nb = rb * t
            nb = det.noise(Nb + dN, t, nfr)
            sig_c0 = cl.clutter_rms_fraction * gfrac * det.rate_from_radiance(bg_base) * t
            p_e = bcfg.cloud_edge_density
            sig_e = gfrac * np.sqrt(p_e * (1.0 - p_e)) * det.rate_from_radiance(edge_dL) * t if edge_on else np.zeros(idx.size)
            sig_c = np.hypot(sig_c0, sig_e)
            sigma = np.hypot(nb.total, sig_c)
            out["clutter_fine_e"][idx] = cl.clutter_rms_fraction * det.rate_from_radiance(bg_base) * t
            out["edge_level_e"][idx] = det.rate_from_radiance(edge_dL) * t
            out["signal_e"][idx], out["t_int_ms"][idx], out["bg_e"][idx] = dN, t * 1e3, Nb
            out["sigma_noise"][idx], out["sigma_clutter"][idx], out["sigma_edge"][idx] = nb.total, sig_c, sig_e
            out["sigma_shot"][idx], out["sigma_dark"][idx], out["sigma_read"][idx] = nb.shot, nb.dark_shot, nb.read
            out["sigma_fpn"][idx], out["sigma_quant"][idx] = nb.fpn, nb.quant
            out["well_fill"][idx] = nb.mean_e / cfg.detector.full_well_e        # source pixel: scene, optics glow and dark charge
            out["well_fill_bg"][idx] = det.noise(Nb, t, nfr).mean_e / cfg.detector.full_well_e   # a background pixel beside it
            out["snr"][idx] = dN / sigma
            out["scr"][idx] = np.where(sig_c > 0, dN / np.maximum(sig_c, 1e-300), np.nan)
        rd = detail_range_km if detail_range_km is not None else float(np.sqrt(ranges[0] * ranges[-1]))
        j = int(np.argmin(np.abs(np.log(R / rd)))) if R.size else 0
        sel = _band_idx(g, cfg.band.lambda_min_um, cfg.band.lambda_max_um)
        order = np.argsort(g.lam_um[sel])
        spectra = dict(range_km=float(R[j]), lam_um=g.lam_um[sel][order], intensity_w_sr_per_um=(I_nu * g.nu ** 2 * 1e-4)[sel][order],
                       tau=tau[j][sel][order], response=det.S[sel][order])
    snr = out["snr"]
    far0 = det_cfg.false_alarms_per_hour
    n_thr = max(n_eff, m)
    def curves(far):
        pfa, k = threshold_sigma(far, npix, looks_s, m, n_thr)
        pdv = pd_fluctuating(np.nan_to_num(snr, nan=0.0), k, m, n_thr, sigma_fl) if looks_ok else np.zeros(n)
        return pfa, k, np.where(np.isfinite(snr), pdv, np.nan)
    pfa0, k0, pd0 = curves(far0)
    pd_far = []
    for fac in FAR_FACTORS:
        far = far0 * fac
        if 1e-6 <= far <= 1e6:
            pfa, k, pdv = curves(far)
            pd_far.append(dict(far_per_hour=far, pfa_look=pfa, threshold_sigma=k, pd=pdv))
    r_far = []
    for far in FAR_SWEEP:
        _p, _k, pdv = curves(float(far))
        r_far.append(dict(far_per_hour=float(far), r50=engine.range_at_pd(ranges, pdv, 0.5), r90=engine.range_at_pd(ranges, pdv, 0.9)))
    K = scn.cumulative_scans
    pd_cum = [dict(scans=int(kk), pd=cumulative_pd(pd0, kk)) for kk in sorted({1, 2, 5, 10, K})]
    pd_cumK = cumulative_pd(pd0, K)
    jd = int(np.nanargmin(np.abs(np.log(ranges / (spectra["range_km"] if spectra else ranges[0]))))) if spectra else 0
    ks = np.arange(1, 21)
    cum_detail = dict(range_km=float(ranges[jd]), scans=ks, pd=cumulative_pd(pd0[jd], ks) if np.isfinite(pd0[jd]) else np.full(ks.size, np.nan),
                      time_s=ks * timing["revisit_s"])
    # sun exclusion
    az0, el0 = icfg.geometry.los_azimuth_deg, scn.el_center_deg
    d_az, d_el = (fov_deg if scn.mode == "staring" else (max(scn.for_az_deg, fov_deg[0]), max(scn.for_el_deg, fov_deg[1])))
    sep = sun_separation_deg(atmos.sun_az, atmos.sun_el, az0, el0, d_az, d_el)
    sun = dict(az_deg=atmos.sun_az, el_deg=atmos.sun_el, separation_deg=sep, exclusion_deg=scn.sun_exclusion_deg,
               warn=bool(atmos.sun_el > -5.0 and sep < scn.sun_exclusion_deg))
    head = dict(r50=engine.range_at_pd(ranges, pd0, 0.5), r90=engine.range_at_pd(ranges, pd0, 0.9),
                r90_cum=engine.range_at_pd(ranges, pd_cumK, 0.9), cumulative_scans=K,
                pfa_look=pfa0, threshold_sigma=k0, looks_per_s=looks_s, n_pixels=npix,
                far_check_per_hour=false_alarm_rate_per_hour(pfa0, npix, looks_s, m, n_thr),
                far_per_scan=far0 / 3600.0 * timing["revisit_s"],
                snr_max=float(np.nanmax(np.abs(snr))) if np.isfinite(snr).any() else None,
                ifov_urad=fom["ifov_urad"], fov_deg=list(fov_deg), sun_el_deg=atmos.sun_el, background=sorted(bg_labels))
    from . import validity
    notices = _irst_notices(validity.check(cfg))
    def amber(keys, module, reason, label="assumption"):
        notices.append(dict(level="amber", label=label, keys=keys, module=module, reason=reason))
    amber(["clutter.clutter_rms_fraction"], "clutter.py (parametric clutter)",
          "Clutter parameters are assumptions; no sky or cloud statistics were measured or compared.")
    amber(["detection.false_alarms_per_hour"], "irst.py (Gaussian tail)",
          "The false-alarm threshold assumes Gaussian noise; real focal planes have heavier tails, so Pd is optimistic.")
    amber(["source.temperature_k"], "irst.py (point source)", "The source is a generic grey body of assumed temperature, area and emissivity, not measured data.")
    amber(["source.emissivity"], "irst.py (hidden background)",
          "The source hides the background behind it and reflects sky and sun as measured on level ground, whatever its height and shape. When it is "
          "about as bright as its background, small errors in either change the range a lot.", "contrast with the background")
    if src.plume:
        amber(["source.plume", "source.plume_temperature_k", "source.plume_co2_depth"], "plume.py (hot-gas bands)",
              "The breath plume's CO₂ and H₂O bands are illustrative shapes on a 5 cm⁻¹ grid, not line-by-line or measured: the loss of the "
              "band centre over a long path is shown only in a simplified way.", "illustrative plume")
    if sigma_fl > 0:
        amber(["source.fluct_sigma"], "irst.py (fluctuation)", "The log-normal spread is an assumption; one draw per dwell, independent between scans.")
    if scn.mode != "staring":
        amber(["scan.mode"], "irst.py (scan timing)", "Timing ignores turnaround, acceleration and gimbal dynamics; revisit times are lower bounds.")
    if not looks_ok:
        amber(["scan.scan_rate_deg_s", "detection.confirm_m", "detection.frames_integrated"], "irst.py (scan dwell)",
              f"The source is in the field of view for {timing['dwell_s'] * 1e3:.3g} ms, which holds {timing['looks_available']} looks, fewer than "
              f"the {m} needed to confirm: Pd is 0. Scan slower, widen the field of view or confirm with fewer looks.", "dwell too short")
    if t_capped:
        amber(["detection.frame_rate_hz", "scan.smear_limit_px", "detector.max_integration_ms"], "irst.py (integration time)",
              "The integration time is capped by the frame period or, when panoramic, by the smear limit, below what the detector would use.",
              "integration capped")
    wf = out["well_fill"]
    if np.any(np.isfinite(wf) & (wf > 1.0)):
        bad = ranges[np.isfinite(wf) & (wf > 1.0)]
        amber(["detector.integration_time_ms", "detector.auto_fill_fraction", "detector.full_well_e"], "detector.py (well capacity)",
              f"The source pixel over-fills the well (up to {100 * np.nanmax(wf):.0f} %) at {bad.min():.3g}–{bad.max():.3g} km. The model does "
              "not clip at full well, so the SNR there is not physical: shorten the integration time or lower the auto fill fraction.",
              "pixel saturates")
    if ro_info["clamped"]:
        amber(["detection.frame_rate_hz", "readout.outputs", "readout.pixel_clock_mhz", "readout.window_rows"], "readout.py (readout time)",
              f"Reading {ro_info['rows_used']} rows takes {ro_info['t_read_s'] * 1e3:.3g} ms, so the focal plane runs at most "
              f"{ro_info['max_frame_rate_hz']:.4g} frames a second, not the {requested_fps:.4g} asked for. Read fewer rows (a window), "
              "add outputs or clock faster.", "frame rate limited by readout")
    if is_thermal:
        amber(["detector.netd_mk_f1"], "irst.py (uncooled crystal)",
              "An uncooled (thermal) crystal's noise is its NETD at F/1, scaled to the optics; signal and noise are in scene radiance, "
              "not electrons. The NETD is a generic figure, not a measured device; there is no well, dark current or shot noise.",
              "uncooled detector")
    if sun["warn"]:
        amber(["scan.sun_exclusion_deg", "geometry.los_azimuth_deg", "scan.el_center_deg"], "irst.py (sun exclusion)",
              f"The sun is {sep:.3g}° from the {'field of view' if scn.mode == 'staring' else 'field of regard'}, inside the {scn.sun_exclusion_deg:g}° "
              "exclusion angle: expect sun glare and stray light that this model does not include.", "sun near field of regard")
    if bcfg.kind == "cloud":
        amber(["background.kind", "background.cloud_reflectance"], "irst.py (cloud)",
              "Cloud radiance is a grey layer at one height with an assumed reflectance and a two-level edge-clutter model; not compared with data. "
              "Sight lines that do not reach the cloud beyond the source see clear sky.")
    if bcfg.kind == "sea":
        amber(["background.kind", "background.sea_wind_ms"], "irst.py (sea glint)",
              "Sea radiance is emission plus reflected sky plus an isotropic Cox-Munk glint (n = 1.33); no whitecaps, swell, shadowing or "
              "wavelength-dependent index. Not compared with data. It applies only where the sensor looks down onto the sea.")
    res = dict(ranges_km=ranges, pd=pd0, pd_far=pd_far, pd_cum=pd_cum, cum_detail=cum_detail, range_vs_far=r_far, headline=head,
               spectra=spectra, confirm=dict(m=m, n=n_thr, n_set=det_cfg.confirm_n), scan=timing, sun=sun, fluctuation_sigma=sigma_fl,
               notices=notices, readout=dict(ro_info, requested_frame_rate_hz=requested_fps), **out)
    return engine._jsonable(res)


def band_shootout(icfg: IrstConfig, ranges_km=None, bands=None) -> list[dict]:
    """The same source, geometry, optics and detection settings in each band preset (band and detector overridden).

    The presets' detector values are generic family defaults (docs: bands.py), so this compares band choices, not products.
    """
    out = []
    base = icfg.to_dict()
    for name, b in BAND_PRESETS.items():
        if not b["enabled"] or (bands and name not in bands):
            continue
        d = {**base, "band": {**base["band"], **b["overrides"]["band"]}, "detector": {**base["detector"], **b["overrides"]["detector"]}}
        try:
            r = evaluate(IrstConfig.from_dict(d), ranges_km)
        except ValueError as e:
            out.append(dict(band=name, label=b["label"], error=str(e)))
            continue
        out.append(dict(band=name, label=b["label"], ranges_km=r["ranges_km"], pd=r["pd"], r50=r["headline"]["r50"], r90=r["headline"]["r90"],
                        snr=r["snr"], threshold_sigma=r["headline"]["threshold_sigma"]))
    return out


# ----------------------------------------------------------------------------- synthetic image
def clutter_field(n: int, ifov: float, theta_c: float, p: float, mtf, rng, *, apply_mtf: bool = True) -> np.ndarray:
    """One realisation of the clutter field of ``clutter.py`` on an n x n pixel grid, in units of ``sigma`` (the fine-scale rms).

    White Gaussian noise is shaped in the Fourier domain by the amplitude sqrt(S(f)) T(f) / IFOV, which gives a pixel variance
    sum_f S T^2 df^2 (df = 1 / (n IFOV)), i.e. the model's spectrum S(f) = C (1 + (2 pi f theta_c)^2)^(-p/2) seen through the system
    MTF T.  Frequencies above the grid's Nyquist limit cannot be drawn, so the variance is slightly lower than the model's integral.
    """
    f1 = np.fft.fftfreq(n, d=ifov)
    fr = np.hypot(*np.meshgrid(f1, f1))
    c = 2.0 * np.pi * theta_c ** 2 * (p - 2.0)
    S = c * (1.0 + (2.0 * np.pi * fr * theta_c) ** 2) ** (-p / 2.0)
    T = np.asarray(mtf(fr.ravel()), float).reshape(fr.shape) if apply_mtf else 1.0
    A = np.sqrt(S) * T / ifov
    A[0, 0] = 0.0                                          # the mean is the background level, not clutter
    return np.fft.ifft2(np.fft.fft2(rng.standard_normal((n, n))) * A).real


def local_mean_subtract(img: np.ndarray, ifov: float, window_sigma_rad: float) -> np.ndarray:
    """Subtract a Gaussian-weighted local mean (the model's background-removing filter), by FFT (periodic edges)."""
    n = img.shape[0]
    f1 = np.fft.fftfreq(n, d=ifov)
    fr2 = sum(np.meshgrid(f1, f1)[i] ** 2 for i in range(2))
    H = 1.0 - np.exp(-2.0 * np.pi ** 2 * window_sigma_rad ** 2 * fr2)
    return np.fft.ifft2(np.fft.fft2(img) * H).real


def render_sky_image(icfg: IrstConfig, range_km: float, seed: int = 1, size: int = 64, *, with_source: bool = True) -> dict:
    """A synthetic look at one range: one random draw of the statistics the Pd calculation assumes.

    Pixel electrons = background level + structured clutter (the clutter model's power-law field through the system MTF; a
    cloud/clear mask for the cloud background) + Gaussian noise of the model's total noise + the point source's image (PSF sampled at a
    random sub-pixel phase, times a log-normal factor when fluctuation is on).  The detection statistic is the local-mean-subtracted
    frame over the model's total noise sigma; its size is compared with the threshold k.  Not a rendering of real sky or measured data.
    """
    if icfg.detector.kind == "thermal":
        raise ValueError("the synthetic look is drawn in electrons, so it is not offered for an uncooled (thermal) crystal")
    if size < 16 or size > 128 or size % 2:
        raise ValueError("size must be an even number of pixels in 16..128")
    r = evaluate(icfg, [range_km], detail_range_km=range_km)
    if r["snr"][0] is None:
        raise ValueError("no valid path at this range (shorter than the altitude difference)")
    cfg = to_imager_config(icfg)
    atmos, _ = engine.atmos_stage(cfg)
    (path,), _ = engine.path_stage(cfg, atmos, [range_km])
    g = atmos.grid
    opt = Optics(cfg.optics, cfg.detector.pitch_um)
    det = Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    lam_s, lam_w = engine.effective_wavelengths(g, det)
    r0 = [pp.fried_from_integral(path.turb_integral, lam) for lam in lam_s]
    cl, bc, src, dc = icfg.clutter, icfg.background, icfg.source, icfg.detection
    t = r["t_int_ms"][0] * 1e-3
    active = np.sqrt(cfg.detector.fill_factor)
    scan_rate = np.radians(icfg.scan.scan_rate_deg_s) if icfg.scan.mode == "panoramic" else 0.0
    rng = np.random.default_rng(seed)

    def mtf_c(nu):
        return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=t, pixel_active=active)

    def radial(nu):
        return opt.mtf_system(nu, lam_s, lam_w, r0_by_lam=r0, t_int_s=0.0, pixel_active=1.0, include_pixel=False)

    M = 2 * size                                    # draw on a larger periodic tile, show the middle
    theta_c = cl.clutter_corr_mrad * 1e-3
    img = np.full((M, M), r["bg_e"][0], float)
    if cl.clutter_rms_fraction > 0:
        img += r["clutter_fine_e"][0] * clutter_field(M, opt.ifov, theta_c, cl.clutter_exponent, mtf_c, rng)
    edge_pixels = 0.0
    if bc.kind == "cloud" and bc.cloud_edge_density > 0 and r["edge_level_e"][0]:
        base = clutter_field(M, opt.ifov, theta_c, cl.clutter_exponent, lambda f: np.ones_like(f), rng)
        mask = (base > np.quantile(base, 1.0 - bc.cloud_edge_density)).astype(float)
        f1 = np.fft.fftfreq(M, d=opt.ifov)
        T = np.asarray(mtf_c(np.hypot(*np.meshgrid(f1, f1)).ravel()), float).reshape(M, M)
        img += r["edge_level_e"][0] * np.fft.ifft2(np.fft.fft2(mask) * T).real
        edge_pixels = float(mask.mean())
    img += r["sigma_noise"][0] * rng.standard_normal((M, M))
    amp = 1.0
    if with_source and src.fluctuation == "lognormal" and src.fluct_sigma > 0:
        amp = float(np.exp(-0.5 * src.fluct_sigma ** 2 + src.fluct_sigma * rng.standard_normal()))
    c0 = M // 2
    peak_e = 0.0
    if with_source:
        box = point_energy_box(opt.ifov, radial, active_width=active, smear_rad=(cfg.optics.los_rate_urad_s * 1e-6 + scan_rate) * t)
        a, b = (int(v) for v in rng.integers(-(PSF_OS // 2), PSF_OS // 2 + 1, size=2))      # sub-pixel phase of the source
        total_e = r["signal_e"][0] / r["frac"][0] * amp       # all the electrons the source adds (or hides, when negative)
        for j in range(-4, 5):
            for i in range(-4, 5):
                img[c0 + j, c0 + i] += total_e * box[(b + PSF_OS * j) % PSF_N, (a + PSF_OS * i) % PSF_N]
        peak_e = float(total_e * box[b % PSF_N, a % PSF_N])
    sigma_total = float(np.hypot(r["sigma_noise"][0], r["sigma_clutter"][0]))
    z = local_mean_subtract(img, opt.ifov, 0.5 * cl.clutter_window_px * opt.ifov) / sigma_total
    h0, h1 = c0 - size // 2, c0 + size // 2
    crop, zc = img[h0:h1, h0:h1], z[h0:h1, h0:h1]
    k = r["headline"]["threshold_sigma"]
    cx = size // 2
    over = np.argwhere(np.abs(zc) > k)
    far = [(int(j), int(i)) for j, i in over if max(abs(j - cx), abs(i - cx)) > 1]
    near = zc[cx - 1:cx + 2, cx - 1:cx + 2]
    notices = [n for n in r["notices"] if n["module"].startswith(("clutter.py", "irst.py (Gaussian", "irst.py (fluct", "irst.py (cloud", "irst.py (sea", "irst.py (point", "irst.py (hidden"))]
    notices.append(dict(level="amber", label="synthetic image", keys=["clutter.clutter_rms_fraction", "detection.false_alarms_per_hour"],
                        module="irst.py (synthetic image)",
                        reason="One random draw of the statistics the Pd calculation assumes (Gaussian noise, a Matern-type clutter field, a two-level cloud mask, "
                               "log-normal fluctuation, a PSF at a random sub-pixel phase). It is not a rendering of real sky, cloud or sea and cannot show the "
                               "heavy noise tails or structure real sensors have; the statistics were not compared with measurements."))
    return engine._jsonable(dict(
        range_km=range_km, seed=seed, size=size, ifov_urad=opt.ifov * 1e6, frame_e=crop, z=zc, threshold_sigma=k,
        peak_z=float(near.flat[np.argmax(np.abs(near))]), model_snr=r["snr"][0], source_peak_e=peak_e, fluctuation_factor=amp, sigma_total_e=sigma_total,
        bg_e=r["bg_e"][0], cloud_fraction=edge_pixels, false_pixels=far,
        expected_false_pixels=size * size * r["headline"]["pfa_look"], notices=notices, source_pixel=[cx, cx],
        n_looks_note=f"one look of {dc.frames_integrated} averaged frame(s); {dc.confirm_m}-of-{r['confirm']['n']} confirmation is not drawn"))
