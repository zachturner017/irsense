"""Detector + ROIC model: spectral response, photoelectron rates, noise budget, NETD."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import BandCfg, DetectorCfg, OpticsCfg
from .optics import Optics
from .radiometry import H, C, SpectralGrid, planck_nu, to_photons


def _edge(x, w):
    """Smooth 0->1 transition (logistic), 10-90 % width ~ w."""
    return 1.0 / (1.0 + np.exp(-np.clip(x / (w / 4.39), -50, 50)))


def spectral_response(grid: SpectralGrid, band: BandCfg, det: DetectorCfg) -> np.ndarray:
    """Dimensionless in-band response = cold-filter transmission x detector QE(lambda)."""
    lam = grid.lam_um
    filt = _edge(lam - band.lambda_min_um, band.edge_width_um) * _edge(band.lambda_max_um - lam, band.edge_width_um)
    if det.kind == "thermal":
        return filt                                 # flat thermal response inside the filter band
    qe = det.qe_peak * _edge(lam - det.qe_cut_on_um, det.qe_edge_um) * _edge(det.qe_cut_off_um - lam, det.qe_edge_um)
    return filt * qe


K_B_EV = 8.617333262e-5          # Boltzmann constant [eV/K]
HC_EV_UM = 1.239841984           # h c in eV um


def dark_current_scale(det: DetectorCfg) -> float:
    """Dark current at ``temperature_k`` relative to ``dark_ref_temp_k`` (photon detectors).

    Diffusion-limited junction current, J ~ n_i^2 ~ T^3 exp(-Eg / kT), with the gap taken from the cut-off
    wavelength, Eg = 1.2398 / lambda_c [eV] (lambda_c in um):

        D(T) / D(T_ref) = (T / T_ref)^3 exp[(Eg / k)(1 / T_ref - 1 / T)]

    Rogalski, Infrared Detectors, 2nd ed. (2011), ch. 5; the empirical "Rule 07" of Tennant et al. (2008,
    J. Electron. Mater. 37, 1406) has the same exponential dependence on lambda_c T. One mechanism only: at low
    temperature generation-recombination and tunnelling currents take over, so this is an upper-end estimate of
    the cooling benefit; it is a trade-study scaling, not a device model.
    """
    if det.kind != "photon" or det.temperature_k == det.dark_ref_temp_k:
        return 1.0
    eg = HC_EV_UM / det.qe_cut_off_um
    T, T0 = det.temperature_k, det.dark_ref_temp_k
    return float((T / T0) ** 3 * np.exp((eg / K_B_EV) * (1.0 / T0 - 1.0 / T)))


def dark_current_rate(det: DetectorCfg) -> float:
    return det.dark_current_e_s * dark_current_scale(det)


@dataclass
class NoiseBreakdown:
    shot: float
    dark_shot: float
    read: float
    quant: float
    fpn: float
    total: float
    mean_e: float            # total mean charge collected (scene + optics + dark)


class Detector:
    def __init__(self, grid: SpectralGrid, band: BandCfg, det: DetectorCfg, opt: OpticsCfg, optics: Optics):
        self.grid, self.band, self.cfg, self.ocfg, self.optics = grid, band, det, opt, optics
        self.S = spectral_response(grid, band, det)
        self.A_pix = (det.pitch_um * 1e-6) ** 2 * det.fill_factor          # active (photosensitive) area [m^2]
        self.lsb_e = det.full_well_e / 2 ** det.adc_bits
        self._self_emission = None

    @property
    def dark_rate(self) -> float:
        """Dark-current electron rate per pixel [e-/s] at the operating temperature."""
        return dark_current_rate(self.cfg)

    # ----------------------------------------------------------------- rates
    def rate_from_radiance(self, L_nu: np.ndarray) -> np.ndarray | float:
        """Photoelectron rate [e-/s] for an extended scene of spectral radiance ``L_nu``
        (W m^-2 sr^-1 (cm^-1)^-1, at the aperture) filling the pixel.  Accepts (..., n_nu)."""
        ph = to_photons(L_nu, self.grid.nu)
        return self.A_pix * self.optics.omega_eff * self.ocfg.transmission * self.grid.integrate(ph * self.S)

    def self_emission_rate(self) -> float:
        """Photoelectron rate [e-/s] from warm optics, windows and imperfect cold shielding."""
        if self._self_emission is None:
            self._self_emission = self._compute_self_emission_rate()
        return self._self_emission

    def _compute_self_emission_rate(self) -> float:
        o = self.ocfg
        L_opt = o.emissivity_total * planck_nu(self.grid.nu, o.optics_temp_k)
        L_stray = (1.0 - o.cold_shield_efficiency) * planck_nu(self.grid.nu, o.housing_temp_k)
        ph = to_photons(L_opt + L_stray, self.grid.nu)
        return float(self.A_pix * self.optics.omega_eff * self.grid.integrate(ph * self.S))

    # ----------------------------------------------------------------- integration time
    def integration_time_s(self, scene_rate_e_s):
        """Integration time [s]: fixed, or "auto" (fill ``auto_fill_fraction`` of the well, capped).

        Accepts a scalar rate (returns float) or an array of rates (returns an array)."""
        c = self.cfg
        r = np.asarray(scene_rate_e_s, dtype=float)
        if c.integration_time_ms != "auto":
            t = np.full(r.shape, float(c.integration_time_ms) * 1e-3)
        else:
            total = r + self.self_emission_rate() + self.dark_rate
            t = np.minimum(c.auto_fill_fraction * c.full_well_e / np.maximum(total, 1.0), c.max_integration_ms * 1e-3)
        return float(t) if t.ndim == 0 else t

    # ----------------------------------------------------------------- noise
    def noise(self, scene_e, t_int, n_frames: int = 1) -> NoiseBreakdown:
        """1-sigma noise of a pixel with mean scene charge ``scene_e`` (electrons per frame).

        Scalars in give floats out; arrays (e.g. one value per range) give arrays out."""
        c = self.cfg
        scalar = np.ndim(scene_e) == 0 and np.ndim(t_int) == 0
        scene_e, t_int = np.asarray(scene_e, dtype=float), np.asarray(t_int, dtype=float)
        opt_e = self.self_emission_rate() * t_int
        dark_e = self.dark_rate * t_int
        sig_e = scene_e + opt_e                        # photo-charge (shot noise source)
        total_e = sig_e + dark_e
        shot = np.sqrt(np.maximum(sig_e, 0.0))
        dark_shot = np.sqrt(dark_e)
        quant = self.lsb_e / np.sqrt(12.0)
        tmp = np.sqrt(shot ** 2 + dark_shot ** 2 + c.read_noise_e ** 2 + quant ** 2) / np.sqrt(n_frames)
        fpn = c.fpn_fraction * sig_e                   # NUC residual: not reduced by frame averaging
        tot = np.hypot(tmp, fpn)
        read = np.broadcast_to(c.read_noise_e / np.sqrt(n_frames), tot.shape)
        qn = np.broadcast_to(quant / np.sqrt(n_frames), tot.shape)
        parts = (shot / np.sqrt(n_frames), dark_shot / np.sqrt(n_frames), read, qn, fpn, tot, total_e)
        if scalar:
            parts = tuple(float(x) for x in parts)
        return NoiseBreakdown(*parts)

    # ----------------------------------------------------------------- figures of merit
    def figures_of_merit(self, T_scene_k: float = 300.0) -> dict:
        """Lab-condition NETD and responsivities: blackbody scene, no atmosphere."""
        c, o = self.cfg, self.ocfg
        if c.kind == "thermal":
            F = self.optics.fnum
            netd = c.netd_mk_f1 * 1e-3 * (1 + 4 * F ** 2) / 5.0 / o.transmission
            dLdT = float(self.grid.integrate(self.S * (planck_nu(self.grid.nu, T_scene_k + 0.5)
                                                       - planck_nu(self.grid.nu, T_scene_k - 0.5))))
            return dict(NETD_mK=netd * 1e3, dL_dT=dLdT, t_int_ms=np.nan, well_fill=np.nan,
                        resp_e_per_K=np.nan, resp_e_per_Wm2sr=np.nan, F_number=F, ifov_urad=self.optics.ifov * 1e6)
        L1 = planck_nu(self.grid.nu, T_scene_k - 0.5)
        L2 = planck_nu(self.grid.nu, T_scene_k + 0.5)
        Lb = planck_nu(self.grid.nu, T_scene_k)
        t = self.integration_time_s(float(self.rate_from_radiance(Lb)))
        r1, r2, rb = (float(self.rate_from_radiance(x)) for x in (L1, L2, Lb))
        dN_dT = (r2 - r1) * t
        nb = self.noise(rb * t, t)
        # in-band (filter) blackbody radiance derivative, unweighted by QE
        filt = spectral_response(self.grid, self.band, DetectorCfg(kind="thermal"))
        dLdT = float(self.grid.integrate(filt * (L2 - L1)))
        return dict(
            NETD_mK=1e3 * nb.total / dN_dT, t_int_ms=t * 1e3, well_fill=nb.mean_e / self.cfg.full_well_e,
            resp_e_per_K=dN_dT, resp_e_per_Wm2sr=dN_dT / dLdT, dL_dT=dLdT,
            F_number=self.optics.fnum, ifov_urad=self.optics.ifov * 1e6,
            noise_e=nb.total, bg_e=nb.mean_e, dl_per_K=dN_dT / self.lsb_e,
        )
