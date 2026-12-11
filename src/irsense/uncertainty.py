"""Uncertainty envelope: a small ensemble over the least certain inputs.

The thermal model is not field-validated, and visibility, turbulence and emissivity are rarely known
well. The ensemble varies them together and reports the spread of Pd at each range and of the
headline range, so a reader sees how much a number can move for plausible input errors. It is a
sensitivity band, not a calibrated confidence interval: the spans are stated assumptions.

Members (Latin hypercube over six unit variables, fixed seed, so a configuration always gives the
same envelope; McKay, Beckman & Conover, *Technometrics* 21, 239 (1979)):

=====================  ================================================================================
background T           offset uniform in ±``dT_k`` (default 3 K, the README's stated thermal-model
                       uncertainty); radiance only, the thermal state is not re-solved
target T               one offset for the whole (single-temperature) box, uniform in ±``dT_tg_k``;
                       default is the config's ``scene.target.temperature_sigma_k`` (3 K)
emissivity             independent offsets for target and background, uniform in ±``d_eps``
                       (default 0.02), clipped to [0, 1]; radiance only
visibility             three equally likely levels V / ``vis_factor``, V, V × ``vis_factor`` (default 1.5),
                       stratified (each level gets a third of the members); recomputes the atmosphere
                       and paths, so only two extra atmosphere states are cached
turbulence             path-integrated Cn² multiplied by a log-uniform factor in [1/``cn2_factor``,
                       ``cn2_factor``] (default 3); r0 scales as factor^(−3/5)
=====================  ================================================================================

Members run on the configuration's full range sweep (a coarser grid moves the interpolated Pd 0.9
crossing by several km) with the full-fidelity thermal state; the nominal member is the same
evaluation with no perturbation and equals the displayed result.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import qmc

from . import engine
from .config import Config
from .engine import Perturbation

DEFAULTS = dict(n=12, dT_k=3.0, d_eps=0.02, vis_factor=1.5, cn2_factor=3.0, seed=20240601)
MAX_MEMBERS = 32


def members(n: int, *, dT_k: float, dT_tg_k: float | None = None, d_eps: float, vis_factor: float, cn2_factor: float, seed: int) -> list[dict]:
    """The ensemble design: one dict per member with the perturbation and the visibility factor."""
    dT_tg_k = dT_k if dT_tg_k is None else dT_tg_k
    u = qmc.LatinHypercube(d=6, seed=seed).random(n)
    out = []
    for r in u:
        out.append(dict(
            perturb=Perturbation(dT_bg_k=float((2 * r[0] - 1) * dT_k), dT_tg_k=float((2 * r[1] - 1) * dT_tg_k),
                                 d_eps_bg=float((2 * r[2] - 1) * d_eps), d_eps_tg=float((2 * r[3] - 1) * d_eps),
                                 turb_scale=float(cn2_factor ** (2 * r[4] - 1))),
            vis_factor=float(vis_factor ** (int(min(r[5] * 3, 2)) - 1)),
        ))
    return out


def ensemble(cfg: Config, *, n: int = DEFAULTS["n"], dT_k: float = DEFAULTS["dT_k"], dT_tg_k: float | None = None, d_eps: float = DEFAULTS["d_eps"],
             vis_factor: float = DEFAULTS["vis_factor"], cn2_factor: float = DEFAULTS["cn2_factor"],
             seed: int = DEFAULTS["seed"], ranges_km=None, cancel=None) -> dict:
    """Pd at each range for every member, its min / median / max, and the spread of the headline ranges."""
    if not 2 <= n <= MAX_MEMBERS:
        raise ValueError(f"ensemble size must be 2..{MAX_MEMBERS}")
    R = engine.default_ranges(cfg) if ranges_km is None else np.asarray(ranges_km, float)
    thermal, _ = engine.thermal_stage(cfg, "full")
    if dT_tg_k is None:
        dT_tg_k = cfg.scene.target.temperature_sigma_k
    design = members(n, dT_k=dT_k, dT_tg_k=dT_tg_k, d_eps=d_eps, vis_factor=vis_factor, cn2_factor=cn2_factor, seed=seed)
    V = cfg.atmosphere.visibility_km
    variants: dict[float, tuple[Config, engine.AtmosState]] = {}
    pd, heads = [], {"range_pd50": [], "range_pd90": []}
    for m in design:
        engine._check(cancel)
        f = m["vis_factor"]
        if f not in variants:
            c = cfg if f == 1.0 else cfg.with_overrides({"atmosphere": {"visibility_km": min(300.0, V * f)}})
            variants[f] = (c, engine.atmos_stage(c)[0])
        c, atmos = variants[f]
        res = engine.evaluate(c, R, fidelity="full", cancel=cancel, thermal=thermal, atmos=atmos, perturb=m["perturb"])
        pd.append(res["pd"])
        for k, h in engine.headline(res).items():
            heads[k].append(h)
    nominal = engine.evaluate(cfg, R, fidelity="full", cancel=cancel, thermal=thermal)
    pd = np.array(pd)
    ok = np.all(np.isfinite(pd), axis=0)

    def band(fn):
        out = np.full(R.size, np.nan)
        out[ok] = fn(pd[:, ok], axis=0)
        return out

    def spread(hs):
        vals = [h["value_km"] for h in hs if h["value_km"] is not None]
        return dict(min_km=min(vals) if vals else None, median_km=float(np.median(vals)) if vals else None,
                    max_km=max(vals) if vals else None,
                    n_within=sum(h["status"] == "within" for h in hs), n_beyond=sum(h["status"] == "beyond" for h in hs),
                    n_never=sum(h["status"] == "never" for h in hs))

    return dict(range_km=R, pd_min=band(np.min), pd_median=band(np.median), pd_max=band(np.max), pd_nominal=nominal["pd"],
                headline={k: spread(v) for k, v in heads.items()}, nominal_headline=engine.headline(nominal), n=n,
                spans=dict(dT_k=dT_k, dT_tg_k=dT_tg_k, d_eps=d_eps, vis_factor=vis_factor, cn2_factor=cn2_factor, seed=seed),
                members=[dict(m["perturb"].__dict__, vis_factor=m["vis_factor"]) for m in design])
