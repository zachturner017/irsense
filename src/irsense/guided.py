"""Guided scenarios: short, illustrative walk-throughs of one effect each.

Each scenario is a base configuration (overrides on the defaults), a sequence of steps (overrides on
the base) and a claim about the direction of the effect. The claim is stated as ratios of the range
at Pd 0.9 between steps (``expect``), and ``tests/test_scenarios.py`` checks every one against the
model, so the text cannot drift from what the model does. All values are generic and illustrative.

``expect`` entries:

* ``{"ratio": [i, j], "gt": x}``: range(step i) / range(step j) > x  (``lt`` for <)
* ``{"gain": [[i, j], [k, l]], "gt": m}``: range(i)/range(j) − range(k)/range(l) > m

A range is only a lower bound when Pd ≥ 0.9 to the end of the sweep ("beyond"); :func:`check`
accepts such a value only where a lower bound proves the claim (numerator of ``gt``, denominator of
``lt``).
"""
from __future__ import annotations

from .bands import BAND_PRESETS
from .config import Config
from .engine import evaluate, headline

_SWEEP = {"platform": {"ranges": {"start_km": 2.0, "stop_km": 150.0, "num": 30, "log": True}}}
_GROUND = {"platform": {"altitude_agl_m": 10.0, "ranges": {"start_km": 2.0, "stop_km": 80.0, "num": 30, "log": True}},
           "site": {"local_hour": 13.0}, "scene": {"target": {"length_m": 2.0, "width_m": 1.0, "height_m": 1.0}},
           "detector": {"integration_time_ms": "auto"}}      # the f/1 optics would over-fill the well at 3 ms
_MWIR = BAND_PRESETS["MWIR"]["overrides"]          # the app's band switch values (auto integration time)
_LWIR = BAND_PRESETS["LWIR"]["overrides"]
_TROPICAL = {"atmosphere": {"model": "tropical", "air_temp_c": 30.0, "rh_pct": 85.0}}
_ARCTIC = {"atmosphere": {"model": "subarctic_winter", "air_temp_c": -10.0, "rh_pct": 60.0}}


def merge(a: dict, b: dict) -> dict:
    """Nested dict merge; ``b`` wins."""
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


SCENARIOS: list[dict] = [
    dict(
        id="humid-band",
        title="Humid air favours MWIR",
        question="Water vapour absorbs more strongly across 8–12 µm than in the 3–5 µm window. Which band sees further in warm, humid air, and does that hold in cold, dry air?",
        base={"platform": {"ranges": {"start_km": 2.0, "stop_km": 300.0, "num": 30, "log": True}}},   # cold dry air passes 150 km
        steps=[
            dict(label="MWIR, warm humid", overrides=merge(_MWIR, _TROPICAL)),
            dict(label="LWIR, warm humid", overrides=merge(_LWIR, _TROPICAL)),
            dict(label="MWIR, cold dry", overrides=merge(_MWIR, _ARCTIC)),
            dict(label="LWIR, cold dry", overrides=merge(_LWIR, _ARCTIC)),
        ],
        claim=("In warm humid air the MWIR imager detects at more than 1.5 times the LWIR range; in cold dry air "
               "the LWIR imager does at least as well as the MWIR one."),
        look="Watch the transmittance curve in plot 3 and the atmospheric-loss bar in plot 2.",
        expect=[{"ratio": [0, 1], "gt": 1.5}, {"ratio": [3, 2], "gt": 1.0}],
    ),
    dict(
        id="crossover",
        title="Thermal crossover",
        question="Target and ground heat and cool at different rates. What happens to detection range when their temperatures cross?",
        base=_SWEEP,
        steps=[
            dict(label="14:00", overrides={"site": {"local_hour": 14.0}}),
            dict(label="03:00", overrides={"site": {"local_hour": 3.0}}),
            dict(label="19:18 (evening crossover)", overrides={"site": {"local_hour": 19.3}}),
        ],
        claim="Near the evening crossover the range falls to under a quarter of its afternoon value, and below the night-time value.",
        look="Plot 4 marks the crossover times; plot 2's contrast bar nearly vanishes there.",
        expect=[{"ratio": [2, 0], "lt": 0.25}, {"ratio": [2, 1], "lt": 1.0}],
    ),
    dict(
        id="fog",
        title="A shallow fog layer",
        question="A 200 m fog layer with 300 m visibility sits on the ground. How much of the clear-air range survives?",
        base=_SWEEP,
        steps=[
            dict(label="clear", overrides={}),
            dict(label="fog, 300 m visibility, 200 m deep", overrides={"atmosphere": {"fog_visibility_km": 0.3, "fog_depth_m": 200.0}}),
        ],
        claim="The fog removes more than half of the detection range, even though it fills only the last 200 m of height.",
        look="Plot 3: the fog's extinction is nearly flat with wavelength at this visibility.",
        expect=[{"ratio": [1, 0], "lt": 0.5}],
    ),
    dict(
        id="aperture-jitter",
        title="Aperture gains need a steady line of sight",
        question="A 50 % larger aperture collects 2.25× the light and narrows the diffraction blur. Does it still pay when the line of sight jitters by 30 µrad?",
        base=_SWEEP,
        steps=[
            dict(label="10 cm aperture, 2 µrad jitter", overrides={"optics": {"jitter_urad_rms": 2.0}}),
            dict(label="15 cm aperture, 2 µrad jitter", overrides={"optics": {"jitter_urad_rms": 2.0, "aperture_diameter_m": 0.15}}),
            dict(label="10 cm aperture, 30 µrad jitter", overrides={"optics": {"jitter_urad_rms": 30.0}}),
            dict(label="15 cm aperture, 30 µrad jitter", overrides={"optics": {"jitter_urad_rms": 30.0, "aperture_diameter_m": 0.15}}),
        ],
        claim="With a steady line of sight the larger aperture adds over 20 % of range; with 30 µrad jitter it adds much less.",
        look="Plot 5: jitter dominates the MTF and the ensquared energy; the what-changed chip splits the gain.",
        expect=[{"ratio": [1, 0], "gt": 1.2}, {"gain": [[1, 0], [3, 2]], "gt": 0.2}],
    ),
    dict(
        id="frames-fpn",
        title="Frame averaging and fixed-pattern noise",
        question="Averaging 16 frames cuts temporal noise by 4. Does residual fixed-pattern noise let it help?",
        base=_SWEEP,
        steps=[
            dict(label="FPN 0.001 %, 1 frame", overrides={"detector": {"fpn_fraction": 1e-5}}),
            dict(label="FPN 0.001 %, 16 frames", overrides={"detector": {"fpn_fraction": 1e-5}, "processing": {"frames_integrated": 16}}),
            dict(label="FPN 0.1 %, 1 frame", overrides={"detector": {"fpn_fraction": 1e-3}}),
            dict(label="FPN 0.1 %, 16 frames", overrides={"detector": {"fpn_fraction": 1e-3}, "processing": {"frames_integrated": 16}}),
        ],
        claim="With low fixed-pattern noise, 16 frames add over 30 % of range; with 0.1 % residual non-uniformity they add under 20 %.",
        look="Plot 6: fixed-pattern noise does not fall with averaging and takes over the noise budget.",
        expect=[{"ratio": [1, 0], "gt": 1.3}, {"ratio": [3, 2], "lt": 1.2}],
    ),
    dict(
        id="turbulence-ifov",
        title="Turbulence and a narrow field of view",
        question="Near the ground on a hot afternoon the air boils. Which suffers more: a wide-field or a narrow-field (long focal length) imager?",
        base=_GROUND,
        steps=[
            dict(label="f = 0.1 m, weak turbulence", overrides={"optics": {"focal_length_m": 0.1}, "atmosphere": {"cn2_surface": 1e-15}}),
            dict(label="f = 0.1 m, strong turbulence", overrides={"optics": {"focal_length_m": 0.1}, "atmosphere": {"cn2_surface": 1e-13}}),
            dict(label="f = 0.6 m, weak turbulence", overrides={"optics": {"focal_length_m": 0.6}, "atmosphere": {"cn2_surface": 1e-15}}),
            dict(label="f = 0.6 m, strong turbulence", overrides={"optics": {"focal_length_m": 0.6}, "atmosphere": {"cn2_surface": 1e-13}}),
        ],
        claim=("On a near-ground path to a small target, strong turbulence costs the narrow-field imager over 20 % more of its "
               "range than the wide-field one, whose pixels are already larger than the turbulent blur."),
        look="Plot 5: the turbulence MTF against the pixel MTF. The 10 m sensor height is outside the validated altitudes (amber).",
        expect=[{"gain": [[1, 0], [3, 2]], "gt": 0.2}],
    ),
    dict(
        id="pfa",
        title="The price of fewer false alarms",
        question="Cutting the per-pixel false-alarm rate 10,000-fold raises the threshold from 3.9 to 5.7 σ. How much range does that cost?",
        base=_SWEEP,
        steps=[
            dict(label="Pfa 1e-4", overrides={"processing": {"pfa_per_pixel": 1e-4}}),
            dict(label="Pfa 1e-8", overrides={"processing": {"pfa_per_pixel": 1e-8}}),
        ],
        claim=("Less than 20 % of range: at long range the SNR falls steeply with distance (atmospheric loss), so a higher "
               "threshold is reached only a little closer in."),
        look="Plot 1: the threshold line moves up the SNR curve where it is steepest.",
        expect=[{"ratio": [1, 0], "lt": 1.0}, {"ratio": [1, 0], "gt": 0.8}],
    ),
]


def config(s: dict, step: int) -> Config:
    return Config().with_overrides(merge(s["base"], s["steps"][step]["overrides"]))


def ranges(s: dict) -> list[dict]:
    """Range at Pd 0.9 of every step (``value_km``, ``status``)."""
    return [headline(evaluate(config(s, i)))["range_pd90"] for i in range(len(s["steps"]))]


def check(s: dict, r: list[dict]) -> list[tuple[bool, str]]:
    """Evaluate each ``expect`` entry on the step ranges ``r``: (holds, description)."""
    def val(i, lower_bound_ok):
        h = r[i]
        if h["status"] == "within" or (h["status"] == "beyond" and lower_bound_ok):
            return h["value_km"]
        return None

    out = []
    for e in s["expect"]:
        if "ratio" in e:
            i, j = e["ratio"]
            gt = "gt" in e
            a, b = val(i, gt), val(j, not gt)
            if a is None or b is None:
                out.append((False, f"step {i} or {j} has no usable range ({r[i]['status']}, {r[j]['status']})"))
                continue
            x = a / b
            ok = x > e["gt"] if gt else x < e["lt"]
            out.append((ok, f"range[{i}]/range[{j}] = {x:.3f} {'>' if gt else '<'} {e.get('gt', e.get('lt'))}"))
        else:
            (i, j), (k, m) = e["gain"]
            vals = [val(n, False) for n in (i, j, k, m)]
            if None in vals:
                out.append((False, "a step has no crossing inside the sweep"))
                continue
            d = vals[0] / vals[1] - vals[2] / vals[3]
            out.append((d > e["gt"], f"gain difference = {d:.3f} > {e['gt']}"))
    return out


def public() -> list[dict]:
    """The scenarios as the web app needs them (no ``expect`` internals)."""
    return [dict(id=s["id"], title=s["title"], question=s["question"], claim=s["claim"], look=s["look"],
                 base=s["base"], steps=s["steps"]) for s in SCENARIOS]
