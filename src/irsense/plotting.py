"""Matplotlib figures (Agg backend) for the performance report."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from . import propagation as pp

plt.rcParams.update({"figure.dpi": 130, "axes.grid": True, "grid.alpha": 0.3, "axes.spines.top": False,
                     "axes.spines.right": False, "font.size": 9})
COL = plt.rcParams["axes.prop_cycle"].by_key()["color"]


def _save(fig, outdir, name):
    p = Path(outdir) / name
    fig.tight_layout(); fig.savefig(p); plt.close(fig)
    return p


def fig_atmosphere_spectra(scenarios: dict, outdir, ref_range_km=10.0):
    fig, ax = plt.subplots(figsize=(9, 3.8))
    for (name, sc), c in zip(scenarios.items(), COL):
        geom, _ = sc._path_for(max(ref_range_km, sc.cfg.platform.altitude_agl_m / 1000 + 0.5))
        ps = pp.integrate_path(sc.profile, sc.hydro, geom, sc.grid)
        ax.plot(sc.grid.lam_um, ps.tau_total[-1], color=c, lw=1.1, label=name)
    sc0 = next(iter(scenarios.values()))
    ax.axvspan(sc0.cfg.band.lambda_min_um, sc0.cfg.band.lambda_max_um, color="grey", alpha=0.12, label="sensor band")
    ax.set(xlabel="wavelength (µm)", ylabel="path transmittance", ylim=(0, 1.02),
           title=f"Spectral transmittance, ~{ref_range_km:.0f} km slant path (LBLRTM-fitted band model + hydrometeors)")
    ax.legend(ncol=2, fontsize=7)
    return _save(fig, outdir, "01_atmosphere_spectra.png")


def _lines(results: dict, key, ylabel, title, outdir, fname, logy=False, hline=None):
    fig, ax = plt.subplots(figsize=(6.6, 4))
    for (n, r), c in zip(results.items(), COL):
        ax.plot(r.range_km, r[key], "-o", ms=3, color=c, label=n)
    if hline is not None:
        ax.axhline(hline[0], color="k", ls="--", lw=0.8); ax.text(ax.get_xlim()[0], hline[0], " " + hline[1], va="bottom", fontsize=7)
    ax.set(xlabel="slant range (km)", ylabel=ylabel, title=title)
    if logy:
        ax.set_yscale("log")
    ax.legend(fontsize=7)
    return _save(fig, outdir, fname)


def _snr_plot(results, r0, outdir):
    from .performance import detection_threshold
    fig, ax = plt.subplots(figsize=(6.6, 4))
    for (n, r), c in zip(results.items(), COL):
        ax.plot(r.range_km, np.abs(r["snr"]), "-o", ms=3, color=c, label=n)
        neg = r["snr"] < 0
        if neg.any():
            ax.plot(r.range_km[neg], np.abs(r["snr"][neg]), "o", ms=6, mfc="none", color=c)
    k = detection_threshold(r0.cfg)
    ax.axhline(k, color="k", ls="--", lw=0.8); ax.text(ax.get_xlim()[1], k, f"threshold {k:.2f}σ @ Pfa={r0.cfg.processing.pfa_per_pixel:g} ", va="bottom", ha="right", fontsize=7)
    ax.set(xlabel="slant range (km)", ylabel="|peak-pixel SNR|", yscale="log",
           title="Target SNR vs range (open circles: target colder than background)")
    ax.legend(fontsize=7)
    return _save(fig, outdir, "04_snr_vs_range.png")


def fig_range_curves(results: dict, outdir):
    r0 = next(iter(results.values()))
    paths = [
        _lines(results, "tau_band", "radiance-weighted band transmittance", "Atmospheric transmittance vs range", outdir, "02_band_transmittance_vs_range.png"),
        _lines(results, "dT_app_K", "apparent ΔT at aperture (K)", "Apparent target–background contrast vs range", outdir, "03_apparent_contrast_vs_range.png", logy=True),
        _snr_plot(results, r0, outdir),
        _lines(results, "pd", "probability of detection", f"Pd vs range (Pfa/pixel = {r0.cfg.processing.pfa_per_pixel:g})", outdir, "05_pd_vs_range.png"),
    ]
    if r0.cfg.detector.kind == "photon":
        paths.append(_lines(results, "resp_dl_K", "end-to-end responsivity (DL / K of target ΔT)",
                            "Radiometric responsivity vs range, ground scene and weather", outdir, "06_responsivity_vs_range.png", logy=True))
    if r0.cfg.processing.ttp_enabled:
        paths.append(_lines(results, "ttp_p", "P(task)", f"TTP task probability vs range (V50={r0.cfg.processing.task_v50}, placeholder)", outdir, "07_ttp_task_vs_range.png"))
    return paths


def fig_noise_budget(res, outdir):
    if res.cfg.detector.kind != "photon":
        return None
    fig, ax = plt.subplots(figsize=(6.6, 4))
    for k, lab in [("sigma_shot", "photon shot"), ("sigma_dark", "dark shot"), ("sigma_read", "read"),
                   ("sigma_quant", "quantisation"), ("sigma_fpn", "residual FPN"),
                   ("sigma_clutter", "structured clutter")]:
        ax.plot(res.range_km, res[k], label=lab)
    ax.plot(res.range_km, res["sigma"], "k", lw=2, label="total")
    ax.plot(res.range_km, np.abs(res["dN"]), "k--", label="|signal ΔN|")
    ax.set(xlabel="slant range (km)", ylabel="electrons (1σ)", yscale="log", title=f"Noise budget – {res.name}")
    ax.legend(fontsize=7, ncol=2)
    return _save(fig, outdir, "08_noise_budget.png")


def fig_diurnal(sc, outdir):
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8))
    d = sc.bg_diurnal
    ax[0].plot(d.hours, d.T_surf - 273.15, label=f"background: {sc.bg.name}")
    if sc.tg_diurnal is not None:
        ax[0].plot(sc.tg_diurnal.hours, sc.tg_diurnal.T_surf - 273.15, label=f"target skin: {sc.tg.name}")
    ax[0].plot(d.hours, d.T_air - 273.15, "k:", label="air")
    ax[0].axvline(sc.hour, color="r", lw=0.8)
    ax[0].set(xlabel="local solar time (h)", ylabel="°C", title="Surface energy balance: diurnal temperatures"); ax[0].legend(fontsize=7)
    if sc.tg_diurnal is not None:
        ax[1].plot(d.hours, np.interp(d.hours, sc.tg_diurnal.hours, sc.tg_diurnal.T_surf, period=24.0) - d.T_surf, color=COL[2])
    ax[1].axhline(0, color="k", lw=0.6); ax[1].axvline(sc.hour, color="r", lw=0.8)
    ax[1].set(xlabel="local solar time (h)", ylabel="target − background (K)", title="Thermal contrast (thermal-crossover visible)")
    return _save(fig, outdir, "09_diurnal_temperature.png")


def fig_mtf(sc, outdir, ranges=(5.0, 15.0)):
    opt = sc.optics
    nyq = 1 / (2 * opt.ifov) / 1e3
    xi = np.linspace(0, 1.6 * nyq, 300)
    fig, ax = plt.subplots(figsize=(6.6, 4))
    from .optics import mtf_diffraction, mtf_jitter, mtf_wfe, mtf_pixel
    lam = float(np.sum(sc.lam_s * sc.lam_w)); nu = xi * 1e3
    ax.plot(xi, mtf_diffraction(nu, lam, opt.D, opt.cfg.obscuration_ratio), label="diffraction")
    ax.plot(xi, mtf_wfe(nu, lam, opt.D, opt.cfg.wfe_rms_waves_at_band_center), label="wavefront error")
    ax.plot(xi, mtf_jitter(nu, opt.cfg.jitter_urad_rms * 1e-6), label="jitter")
    ax.plot(xi, mtf_pixel(nu, opt.ifov, np.sqrt(sc.cfg.detector.fill_factor)), label="pixel aperture")
    for R, ls in zip(ranges, ("-", "--")):
        geom, _ = sc._path_for(R)
        r0 = [pp.fried_parameter(geom, l, sc.cfg.atmosphere.cn2_surface, sc.sun_el < 0) for l in sc.lam_s]
        ax.plot(xi, opt.mtf_system(nu, sc.lam_s, sc.lam_w, r0_by_lam=r0, t_int_s=0.0, pixel_active=np.sqrt(sc.cfg.detector.fill_factor)),
                "k", ls=ls, lw=2, label=f"system incl. turbulence, {R:g} km")
    ax.axvline(nyq, color="grey", ls=":"); ax.text(nyq, 0.95, " Nyquist", fontsize=7)
    ax.set(xlabel="spatial frequency (cycles/mrad)", ylabel="MTF", ylim=(0, 1.02), title="MTF budget")
    ax.legend(fontsize=7)
    return _save(fig, outdir, "10_mtf_budget.png")


def fig_images(sc, outdir, ranges):
    fig, axs = plt.subplots(1, len(ranges), figsize=(2.6 * len(ranges), 3.0))
    for ax, R in zip(np.atleast_1d(axs), ranges):
        img, info = sc.render_image(R)
        ax.imshow(img, cmap="gray", interpolation="nearest")
        ax.set_title(f"{R:g} km\n{info['pix']:.0f} px on tgt, SNR {info['snr']:.1f}", fontsize=7)
        ax.axis("off")
    fig.suptitle("Synthetic single-frame imagery (noise included, auto-stretched)", fontsize=9, y=1.06)
    return _save(fig, outdir, "11_synthetic_imagery.png")


def fig_heatmap(grid_vals, x, y, xlabel, ylabel, title, outdir, fname, cbar="SNR", ylabels=None, logx=False):
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    im = ax.pcolormesh(x, y, grid_vals, shading="auto", cmap="viridis")
    fig.colorbar(im, ax=ax, label=cbar)
    ax.set(xlabel=xlabel, ylabel=ylabel, title=title); ax.grid(False)
    if logx:
        ax.set_xscale("log")
    if ylabels is not None:
        ax.set_yticks(y); ax.set_yticklabels(ylabels)
    return _save(fig, outdir, fname)


def fig_tornado(items, base, outdir, label):
    items = sorted(items, key=lambda t: abs(t[2] - t[1]))
    fig, ax = plt.subplots(figsize=(6.6, 0.45 * len(items) + 1.4))
    for i, (name, lo, hi) in enumerate(items):
        ax.barh(i, hi - base, left=base, color=COL[0], alpha=0.85)
        ax.barh(i, lo - base, left=base, color=COL[3], alpha=0.85)
    ax.set_yticks(range(len(items))); ax.set_yticklabels([t[0] for t in items])
    ax.axvline(base, color="k", lw=0.8)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=COL[3], alpha=0.85, label="first value (left of ↔)"),
                       Patch(color=COL[0], alpha=0.85, label="second value (right of ↔)")], fontsize=7, loc="lower right")
    ax.set(xlabel=label, title="Sensitivity ranking (one-at-a-time perturbations)")
    return _save(fig, outdir, "14_sensitivity_tornado.png")


def fig_validation(val, outdir):
    a = val["_arrays"]
    fig, axs = plt.subplots(1, 2, figsize=(10, 3.9))
    lam = 1e4 / a["nu"]
    ok = a["ok"]
    for k, (name, m) in enumerate(a["bands"].items()):
        ref = a["T_ref"][ok][:, m].mean(1); mod = a["T_mod"][ok][:, m].mean(1)
        axs[0].scatter(ref, mod, s=10, alpha=0.7, label=f"{name}  (rms {val['bands'][name]['rms']:.3f})")
    axs[0].plot([0, 1], [0, 1], "k--", lw=0.8)
    axs[0].set(xlabel="reference band-mean transmittance", ylabel="this model", title=f"Held-out paths (n={val['n_cases']})")
    axs[0].legend(fontsize=7)
    idx = np.where(ok)[0]
    j = idx[np.argmin(abs(a["T_ref"][idx].mean(1) - 0.35))]
    axs[1].plot(lam, a["T_ref"][j], label="reference"); axs[1].plot(lam, a["T_mod"][j], label="this model")
    axs[1].set(xlabel="wavelength (µm)", ylabel="transmittance", title="Example held-out spectrum"); axs[1].legend(fontsize=7)
    return _save(fig, outdir, "15_atmosphere_validation.png")
