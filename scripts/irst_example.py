"""Worked IRST case, reproduced independently of ``irsense.irst``, written to docs/IRST_EXAMPLE.md.

The "hand" column is computed here from the formulas in docs/THEORY.md using only numpy/math (own Planck function, own
trapezoid, own Gaussian tail and binomial sum).  The spectra that the atmosphere and detector stages supply (path transmittance,
sky and path radiance, sky and sun illumination, detector response, warm-optics rate) are inputs taken from the program, because those stages are validated
separately (docs/VALIDATION.md) and are not what this case tests.  The "program" column is ``irsense.irst.evaluate``.

    python scripts/irst_example.py          # rewrite docs/IRST_EXAMPLE.md
    python scripts/irst_example.py --check  # exit 1 if the file is out of date
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

from irsense import engine
from irsense import irst
from irsense.detector import Detector
from irsense.irst_config import IrstConfig
from irsense.optics import Optics

DOC = Path(__file__).resolve().parents[1] / "docs" / "IRST_EXAMPLE.md"
RANGE_KM = 130.0
CASE = {"geometry": {"range_start_km": 10, "range_stop_km": 200},
        "clutter": {"clutter_rms_fraction": 0.0},
        "detection": {"false_alarms_per_hour": 1.0, "frame_rate_hz": 100, "frames_integrated": 1, "confirm_m": 2, "confirm_n": 3}}

H, C, KB = 6.62607015e-34, 299792458.0, 1.380649e-23        # SI exact values


def planck_nu(nu_cm, T):
    """Spectral radiance per cm^-1 [W m^-2 sr^-1 (cm^-1)^-1]: 2 h c^2 nu^3 / (exp(h c nu / k T) - 1), nu in m^-1, times 100."""
    nu = nu_cm * 100.0
    return 2.0 * H * C ** 2 * nu ** 3 / np.expm1(H * C * nu / (KB * T)) * 100.0


def trapz(y, x):
    return float(np.sum(0.5 * (y[1:] + y[:-1]) * np.diff(x)))


def q(x):          # Gaussian tail
    return 0.5 * math.erfc(x / math.sqrt(2.0))


def q_inv(p):      # by bisection on q
    lo, hi = -10.0, 40.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if q(mid) > p else (lo, mid)
    return 0.5 * (lo + hi)


def mofn(p, m, n):
    return sum(math.comb(n, j) * p ** j * (1 - p) ** (n - j) for j in range(m, n + 1))


def compute() -> list[dict]:
    icfg = IrstConfig.from_dict(CASE)
    prog = irst.evaluate(icfg, [RANGE_KM])
    cfg = irst.to_imager_config(icfg, [RANGE_KM])
    atmos, _ = engine.atmos_stage(cfg)
    (path,), _ = engine.path_stage(cfg, atmos, [RANGE_KM])
    g = atmos.grid
    opt = Optics(cfg.optics, cfg.detector.pitch_um)
    det = Detector(g, cfg.band, cfg.detector, cfg.optics, opt)
    s, d, o, de = icfg.source, icfg.detection, cfg.optics, cfg.detector
    nu, S, tau = g.nu, det.S, path.tau
    rows = []

    def row(key, label, formula, hand, program, unit="", rel=1e-6):
        rows.append(dict(key=key, label=label, formula=formula, hand=float(hand), program=float(program), unit=unit, rel=rel))

    # 1 intensity in band, 2 inverse square, 3 signal
    ill = atmos.illumination(0.0)
    I_nu = s.emissivity * s.area_m2 * planck_nu(nu, s.temperature_k) + (1.0 - s.emissivity) * s.area_m2 * (ill.E_sky + ill.E_sun_horiz) / math.pi
    I_prog = irst.source_intensity_nu(nu, s) + irst.reflected_intensity_nu(s.area_m2, s.emissivity, ill)
    row("I_band", "In-band intensity before the atmosphere", "∫ S(ν) [ε A B(ν,T) + (1 − ε) A (E_sky + E_sun)/π] dν", trapz(S * I_nu, nu),
        g.integrate(S * I_prog), "W/sr (response-weighted)")
    E_band = trapz(I_nu * tau, nu) / (RANGE_KM * 1e3) ** 2
    row("E_aperture", "Band irradiance at the aperture", "∫ I(ν) τ(ν) dν / R²", E_band, prog["irradiance_w_m2"][0], "W/m²")
    A_ap = math.pi * o.aperture_diameter_m ** 2 / 4.0 * (1.0 - o.obscuration_ratio ** 2)
    row("A_ap", "Collecting area", "π D² (1 − ε_obs²) / 4", A_ap, irst.aperture_area_m2(o.aperture_diameter_m, o.obscuration_ratio), "m²")
    # what the source adds: its own light through the air, less the sky light from beyond it that it hides (where the path
    # is opaque, that light is the air's own glow, dimmed to nothing by the same transmittance)
    hidden = np.where(tau > 1e-6, path.bg_L_path - path.L_path, tau * planck_nu(nu, atmos.T_air))
    excess = I_nu * tau - s.area_m2 * hidden
    ph = trapz(excess * S / (H * C * nu * 100.0), nu) / (RANGE_KM * 1e3) ** 2     # photons s^-1 m^-2 (QE-weighted)
    rate = A_ap * o.transmission * ph
    # background pixel rate (extended source filling the pixel): A_pix Ω_eff τ_opt ∫ S L_b / (h c ν)
    Lb = path.bg_L_path
    A_pix = (de.pitch_um * 1e-6) ** 2 * de.fill_factor
    rb = A_pix * opt.omega_eff * o.transmission * trapz(S * Lb / (H * C * nu * 100.0), nu)
    self_e = det.self_emission_rate()
    dark = det.dark_rate
    t_auto = min(de.auto_fill_fraction * de.full_well_e / max(rb + self_e + dark, 1.0), de.max_integration_ms * 1e-3)
    t = min(t_auto, 1.0 / d.frame_rate_hz)
    row("t_int", "Integration time", "min(f_fill W / (r_b + r_opt + r_dark), t_max, 1/f)", t * 1e3, prog["t_int_ms"][0], "ms")
    F = prog["frac"][0]                                           # point-image fraction: program value, limits tested in tests/test_irst.py
    sig = F * rate * t
    row("S_e", "Signal electrons in the peak pixel", "F t A_ap τ_opt ∫ S [I τ − A (L_b − L_path)] / (R² h c ν) dν", sig, prog["signal_e"][0], "e⁻")
    Nb = rb * t
    row("N_b", "Background electrons", "r_b t", Nb, prog["bg_e"][0], "e⁻")
    scene = Nb + sig
    sig_e = scene + self_e * t
    shot = math.sqrt(sig_e)
    dark_shot = math.sqrt(dark * t)
    quant = (de.full_well_e / 2 ** de.adc_bits) / math.sqrt(12.0)
    nfr = d.frames_integrated
    tmp = math.sqrt(shot ** 2 + dark_shot ** 2 + de.read_noise_e ** 2 + quant ** 2) / math.sqrt(nfr)
    fpn = de.fpn_fraction * sig_e
    sigma = math.hypot(tmp, fpn)
    row("sigma", "Total noise", "√( (σ_shot² + σ_dark² + σ_read² + σ_q²)/N + σ_fpn² )", sigma, prog["sigma_noise"][0], "e⁻")
    snr = sig / sigma
    row("SNR", "Single-look SNR", "S / σ", snr, prog["snr"][0], "")
    cols, rows_px = de.format_px
    npix = cols * rows_px
    looks = d.frame_rate_hz / nfr
    target = d.false_alarms_per_hour / 3600.0 / (npix * looks)
    lo, hi = 1e-300, 0.5
    for _ in range(300):
        mid = math.sqrt(lo * hi)
        lo, hi = (lo, mid) if mofn(mid, d.confirm_m, d.confirm_n) > target else (mid, hi)
    pfa = math.sqrt(lo * hi)
    k = q_inv(pfa / 2.0)                                          # both signs are tested, half of the false alarms each
    row("Pfa", "Per-look false-alarm probability", "solve P_MN(Pfa) = FAR / (3600 N_pix f/N)", pfa, prog["headline"]["pfa_look"], "", rel=1e-4)
    row("k", "Threshold", "Q⁻¹(Pfa / 2)", k, prog["headline"]["threshold_sigma"], "σ", rel=1e-6)
    p1 = q(k - abs(snr))
    pd = mofn(p1, d.confirm_m, d.confirm_n)
    row("Pd1", "Single-look probability of detection", "Q(k − abs(SNR))", p1, q(prog["headline"]["threshold_sigma"] - abs(prog["snr"][0])), "")
    row("Pd", "Confirmed probability of detection (2 of 3)", "Σ_{j=2..3} C(3,j) p^j (1−p)^(3−j)", pd, prog["pd"][0], "")
    far = 3600.0 * npix * looks * mofn(pfa, d.confirm_m, d.confirm_n)
    row("FAR", "False alarms per hour (check)", "3600 N_pix (f/N) P_MN(Pfa)", far, d.false_alarms_per_hour, "/h", rel=1e-4)
    meta = dict(F=F, t_auto=t_auto, self_e=self_e, rb=rb, npix=npix, looks=looks, snr=snr)
    return rows, icfg, meta


def render() -> str:
    rows, icfg, meta = compute()
    s, o, de, d = icfg.source, icfg.optics, icfg.detector, icfg.detection
    L = ["# IRST worked example", "",
         "One case of the IRST page's point-source chain recomputed independently of `irsense.irst` (script `scripts/irst_example.py`,",
         "checked by `tests/test_irst_example.py`; this file is regenerated by the script, not typed). The *hand* column uses only the",
         "formulas of `docs/THEORY.md` (\"IRST page: point-source chain\"), written out with plain numpy/math: its own Planck function,",
         "trapezoid, Gaussian tail and binomial sum. The *program* column is `irsense.irst.evaluate`.", "",
         "Taken from the program as inputs, because other stages validate them (docs/VALIDATION.md) or other tests cover them: the path",
         "transmittance and sky path radiance at this range, the detector response (filter × QE), the warm-optics electron rate, and the",
         f"point-image fraction F = {meta['F']:.4f} (its limits are tested in `tests/test_irst.py`). Nothing here is a comparison with",
         "measured data, so it validates the arithmetic of the chain, not the assumed source.", "",
         "## Case", "",
         f"- Source: grey body, T = {s.temperature_k:g} K, A = {s.area_m2:g} m², ε = {s.emissivity:g}, steady (no fluctuation); generic and illustrative.",
         f"- Geometry: sensor and source both at {icfg.geometry.sensor_altitude_m:g} m, slant range {RANGE_KM:g} km, clear sky behind the source.",
         f"- Sensor: {icfg.band.name} {icfg.band.lambda_min_um:g}–{icfg.band.lambda_max_um:g} µm, D = {o.aperture_diameter_m:g} m, f = {o.focal_length_m:g} m, "
         f"τ_opt = {o.transmission:g}, {de.format_px[0]}×{de.format_px[1]} pixels of {de.pitch_um:g} µm.",
         f"- Detection: {d.frame_rate_hz:g} Hz, {d.frames_integrated} frame per look, {d.confirm_m}-of-{d.confirm_n}, {d.false_alarms_per_hour:g} false alarm per hour, clutter off.", "",
         "## Steps", "", "| Step | Formula | Hand | Program | Unit |", "|---|---|---:|---:|---|"]
    for r in rows:
        L.append(f"| {r['label']} | {r['formula']} | {r['hand']:.6g} | {r['program']:.6g} | {r['unit']} |")
    worst = max(abs(r["hand"] - r["program"]) / max(abs(r["program"]), 1e-300) for r in rows)
    # Rounding residuals near machine epsilon differ between CPUs and BLAS builds, so the document states a bound
    # for them instead of the exact figure; that keeps the file byte-identical on every machine.
    worst_txt = "below 1e-12" if worst < 1e-12 else f"{worst:.1e}"
    L += ["", f"Largest relative difference between the two columns: {worst_txt}. The Pfa and false-alarm rows are held to 1e-4 (bisection tolerance);",
          "every other row is required to agree to 1e-6.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        sys.exit(0 if DOC.exists() and DOC.read_text() == text else 1)
    DOC.write_text(text)
    print(f"wrote {DOC}")
