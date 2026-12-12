"""End-to-end driver: config -> scenarios -> CSV + PNG + HTML report."""
from __future__ import annotations

import base64
import csv
import html
import json
from pathlib import Path

import numpy as np

from . import plotting as pl
from . import sweeps
from .config import Config
from .performance import Results, Scenario


def write_csv(res: Results, path: Path):
    keys = [k for k, v in res.data.items() if np.isfinite(v).any()]
    with open(path, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["range_km"] + keys)
        for i, R in enumerate(res.range_km):
            w.writerow([f"{R:.4f}"] + [f"{res.data[k][i]:.6g}" for k in keys])


def run(cfg: Config, outdir: str | Path, *, sweeps_enabled: bool = True, validate: bool = True, quiet=False) -> dict:
    out = Path(outdir); out.mkdir(parents=True, exist_ok=True)
    log = (lambda *a: None) if quiet else print
    scen_cfgs = {}
    for s_ in cfg.scenarios:
        s_ = dict(s_); name = s_.pop("name", f"scenario{len(scen_cfgs) + 1}")
        scen_cfgs[name] = cfg.with_overrides(s_)
    if not scen_cfgs:
        scen_cfgs["base"] = cfg
    scenarios, results = {}, {}
    for n, c in scen_cfgs.items():
        log(f"  evaluating scenario '{n}' ...")
        scenarios[n] = Scenario(c)
        results[n] = scenarios[n].evaluate()
        results[n].name = n
        write_csv(results[n], out / f"results_{n.replace(' ', '_')}.csv")
    first = next(iter(scenarios.values()))
    figs = [pl.fig_atmosphere_spectra(scenarios, out)]
    figs += pl.fig_range_curves(results, out)
    nb = pl.fig_noise_budget(next(iter(results.values())), out)
    if nb: figs.append(nb)
    figs.append(pl.fig_diurnal(first, out))
    figs.append(pl.fig_mtf(first, out))
    Rmid = float(np.sqrt(results[next(iter(results))].range_km[0] * results[next(iter(results))].range_km[-1]))
    figs.append(pl.fig_images(first, out, [results[next(iter(results))].range_km[0], Rmid, results[next(iter(results))].range_km[-1]]))
    summary = {"scenarios": {n: dict(fom=_clean(r.fom), meta=_clean(r.meta)) for n, r in results.items()}}
    if sweeps_enabled:
        log("  running sweeps ...")
        a = cfg.atmosphere
        vis = np.geomspace(1.0, 50.0, 8); rh = np.linspace(10, 95, 8)
        R_ref = float(np.sqrt(cfg.platform.ranges.start_km * cfg.platform.ranges.stop_km))
        Z = sweeps.sweep_2d(cfg, "atmosphere.visibility_km", vis, "atmosphere.rh_pct", rh, "snr", R_ref)
        figs.append(pl.fig_heatmap(Z, vis, rh, "visibility (km)", "relative humidity (%)",
                                   f"Peak-pixel SNR at {R_ref:.1f} km: weather trade", out, "12_weather_heatmap.png", logx=True))
        hours = np.arange(0, 24, 2.0)
        mats = [m for m in ("grass", "dry_soil", "sand", "concrete", "asphalt", "water") ]
        Zh = np.full((len(mats), len(hours)), np.nan)
        for j, m in enumerate(mats):
            for i, h in enumerate(hours):
                c = cfg.with_overrides({"scene": {"background": m}, "site": {"local_hour": float(h)}})
                Zh[j, i] = Scenario(c).evaluate([R_ref])["dT_app_K"][0]
        fig_h = pl.fig_heatmap(Zh, hours, np.arange(len(mats)), "local solar time (h)", "ground scene",
                               f"Apparent contrast ΔT (K) at {R_ref:.1f} km vs ground scene and time of day", out,
                               "13_scene_time_heatmap.png", cbar="ΔT apparent (K)", ylabels=mats)
        figs.append(fig_h)
        base, rows = sweeps.tornado(cfg, sweeps.default_perturbations(cfg), "snr", R_ref)
        figs.append(pl.fig_tornado(rows, base, out, f"peak-pixel SNR at {R_ref:.1f} km"))
        summary["sensitivity"] = dict(range_km=R_ref, base_snr=base, rows=rows)
    if validate:
        from .explain import validation_summary
        v = validation_summary()      # LBLRTM held-out paths when the reference file is installed
        summary["atmosphere_validation"] = {k: v[k] for k in ("reference", "n_cases", "rms_per_bin", "bands")}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    _html(cfg, results, figs, summary, out)
    return dict(results=results, figures=figs, summary=summary, outdir=out)


def _clean(d):
    return {k: (float(v) if isinstance(v, (int, float, np.floating)) else v) for k, v in d.items()}


def _html(cfg, results, figs, summary, out: Path):
    parts = [f"<h1>IR sensor performance – {html.escape(cfg.name)}</h1>"]
    r0 = next(iter(results.values()))
    fom = r0.fom
    parts.append("<h2>Sensor figures of merit (lab: 300 K blackbody, no atmosphere)</h2><table>")
    for k, v in fom.items():
        parts.append(f"<tr><td>{k}</td><td>{v:.4g}</td></tr>")
    parts.append("</table><h2>Scenario state</h2><table><tr><th>scenario</th><th>T_bg (°C)</th><th>T_tgt (°C)</th><th>sun el (°)</th></tr>")
    for n, r in results.items():
        m = r.meta
        parts.append(f"<tr><td>{html.escape(n)}</td><td>{m['T_bg_K']-273.15:.1f}</td><td>{m['T_tg_K']-273.15:.1f}</td><td>{m['sun_el']:.1f}</td></tr>")
    parts.append("</table>")
    if "atmosphere_validation" in summary:
        v = summary["atmosphere_validation"]
        parts.append(f"<h2>Atmosphere validation vs held-out {v['reference']} (n={v['n_cases']})</h2><table>")
        for k, b in v["bands"].items():
            parts.append(f"<tr><td>{k}</td><td>rms {b['rms']:.3f}</td><td>max {b['max_abs']:.3f}</td><td>bias {b['bias']:+.3f}</td></tr>")
        parts.append("</table>")
    parts.append("<h2>Figures</h2>")
    for p in figs:
        b = base64.b64encode(Path(p).read_bytes()).decode()
        parts.append(f'<img src="data:image/png;base64,{b}" style="max-width:100%;margin:8px 0">')
    css = "body{font-family:system-ui;max-width:1000px;margin:2em auto;padding:0 1em}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:2px 8px;font-size:13px}"
    (out / "report.html").write_text(f"<html><head><meta charset='utf-8'><style>{css}</style></head><body>{''.join(parts)}</body></html>")
