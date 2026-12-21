"""What the player is shown to work from: equation cards, worked examples, derivations, hint tiers, slice tables.

Text in the content may hold ``{b}`` (the Wien constant) and ``{result}`` (a worked example's answer); both are filled
here from :mod:`.formulas`, so no number the player reads is typed into the content by hand.
"""
from __future__ import annotations

from . import formulas as F
from . import model as M


def _fmt(formula: str, value: float) -> str:
    if formula == "band_emission_fraction":
        return f"{value * 100:.2f} %"
    if formula == "airy_diameter_um":
        return f"{value:.1f}"
    return f"{value:.2f}"


def fill(text: str, result: str | None = None) -> str:
    out = text.replace("{b}", f"{F.wien_constant_um_k():.1f}")
    if result is not None:
        out = out.replace("{result}", result)
    return out


def worked_example(eq: M.Equation) -> dict | None:
    we = eq.worked_example
    if we is None:
        return None
    value = F.evaluate(eq.formula, we.given)
    return dict(given=dict(we.given), result=value, text=fill(we.text.text, _fmt(eq.formula, value)))


def _tex_num(v: float) -> str:
    return f"{float(v):g}"


def _sub_peak(given: dict) -> str:
    return (rf"\lambda_{{peak}} = \frac{{{F.wien_constant_um_k():.1f}\ \mu\mathrm{{m\,K}}}}"
            rf"{{{_tex_num(given['temperature_k'])}\ \mathrm{{K}}}}")


def _sub_band(given: dict) -> str:
    lo, hi, t = float(given["lambda_min_um"]), float(given["lambda_max_um"]), float(given["temperature_k"])
    edges = [lo]
    while edges[-1] + 1.0 < hi - 1e-9:                     # the table's one-micron slices
        edges.append(edges[-1] + 1.0)
    edges.append(hi)
    terms = " + ".join(rf"f_{{{_tex_num(a)}\text{{--}}{_tex_num(b)}}}" for a, b in zip(edges, edges[1:]))
    return rf"f_{{{_tex_num(lo)}\text{{--}}{_tex_num(hi)}\,\mu\mathrm{{m}}}} = {terms} \quad (T = {_tex_num(t)}\ \mathrm{{K}})"


# UX item 8: the equation written once with the numbers put in, never with the result (the player works that out).
def _sub_airy(given: dict) -> str:
    return rf"d = 2.44 \times {_tex_num(given['wavelength_um'])}\ \mu\mathrm{{m}} \times {_tex_num(given['f_number'])}"


def _int_tex(v: float) -> str:
    return f"{float(v):,.0f}".replace(",", r"\,")          # 10,000,000 as 10 000 000 (thin spaces)


def _sub_fill(given: dict) -> str:
    return (rf"t_{{full}} = \frac{{{_int_tex(given['full_well_e'])}\ \mathrm{{e^-}}}}"
            rf"{{{_int_tex(given['e_per_ms'])}\ \mathrm{{e^-/ms}}}}")


SUBSTITUTIONS = {"peak_wavelength_um": _sub_peak, "band_emission_fraction": _sub_band, "airy_diameter_um": _sub_airy,
                 "fill_time_ms": _sub_fill}


def card_numbers(eq: M.Equation, puzzle: M.Puzzle | None = None) -> tuple[dict, str] | None:
    """The numbers for the card's substitution line: the puzzle's first numbers that fill the formula's arguments
    (answers in order, then the method), else the worked example's."""
    names = F.FORMULAS[eq.formula][1]
    if puzzle is not None:
        got: dict = {}
        for args in [a.args for a in puzzle.answer] + ([puzzle.method.args] if puzzle.method else []):
            for k in names:
                if k in args and k not in got and isinstance(args[k], (int, float)) and not isinstance(args[k], bool):
                    got[k] = args[k]
        if set(got) == set(names):
            return got, "puzzle"
    if eq.worked_example is not None:
        return dict(eq.worked_example.given), "example"
    return None


def substitution(eq: M.Equation, puzzle: M.Puzzle | None = None) -> dict | None:
    nums = card_numbers(eq, puzzle)
    fn = SUBSTITUTIONS.get(eq.formula)
    if nums is None or fn is None:
        return None
    return dict(tex=fn(nums[0]), source=nums[1])


def equation_card(eq: M.Equation, puzzle: M.Puzzle | None = None) -> dict:
    """A reference card in reading order (UX item 8): words, the equation, one line with numbers put in, the symbols."""
    return dict(id=eq.id, name=eq.name, concept=eq.concept, latex=eq.latex, plain=eq.plain,
                card=fill(eq.card.text) if eq.card else None,
                substitution=substitution(eq, puzzle),
                symbols=[dict(tex=s, meaning=fill(m)) for s, m in eq.symbols],
                derivation=[dict(text=fill(s.text.text), calc=s.calc) for s in eq.derivation],
                worked_example=worked_example(eq))


def hint_ladder(campaign: M.Campaign, puzzle: M.Puzzle) -> list[dict]:
    """The hint tiers in climbing order, each with plain ``text`` (and the equation for the equation tier)."""
    out = []
    h = puzzle.hints
    for tier in h.tiers():
        v = getattr(h, tier)
        if tier in ("nudge", "first_step"):
            out.append(dict(tier=tier, text=fill(v.text)))
        elif tier == "equation":
            eq = campaign.equations[v]
            card = f" {fill(eq.card.text)}" if eq.card else ""
            out.append(dict(tier=tier, text=f"{eq.name}: {fill(eq.plain)}.{card}", equation=equation_card(eq, puzzle)))
        else:
            eq = campaign.equations[v]
            ex = worked_example(eq)
            out.append(dict(tier=tier, text=f"Worked example: {ex['text']}", equation=eq.id))
    return out


def method(m: M.Method | None) -> dict | None:
    if m is None:
        return None
    out = dict(kind=m.kind, args=dict(m.args))
    if m.kind == "slice_table":
        out["slices"] = F.emission_slices(**{k: float(v) for k, v in m.args.items()})
    if m.kind == "spec_sheet":
        from .loader import page_controls
        controls = {**page_controls("irst"), **page_controls("imager")}
        out["rows"] = [dict(r, key=r["key"], unit=controls.get(r["key"], {}).get("unit")) if "key" in r
                       else dict(r, key=r["output"], unit=M.SHEET_OUTPUTS[r["output"]]) for r in m.args["rows"]]
    return out


SPECTRUM_GRID = (0.5, 40.0, 400)       # µm from, µm to, points (log-spaced): covers a 1500 K forge to a 200 K stone
MAX_CURVES = 6


def spectrum(temperatures_k: list[float], band: tuple[float, float] | None = None) -> dict:
    """Blackbody curves for the lesson plot: radiance per µm, each curve's peak, and its share in ``band``."""
    import numpy as np
    if not temperatures_k or len(temperatures_k) > MAX_CURVES:
        raise ValueError(f"give 1 to {MAX_CURVES} temperatures")
    if any(not (50.0 <= t <= 6000.0) for t in temperatures_k):
        raise ValueError("temperatures must be between 50 and 6000 K")
    if band is not None and not (0.5 <= band[0] < band[1] <= 40.0):
        raise ValueError("the band must lie between 0.5 and 40 µm, short edge first")
    lo, hi, n = SPECTRUM_GRID
    lam = np.geomspace(lo, hi, n)
    curves = []
    for t in temperatures_k:
        c = dict(temperature_k=t, radiance=[float(v) for v in F.spectral_radiance_um(lam, t)],
                 peak_um=F.peak_wavelength_um(t))
        if band is not None:
            c["band_share"] = F.band_emission_fraction(band[0], band[1], t)
        curves.append(c)
    return dict(lam_um=[float(x) for x in lam], curves=curves, band=list(band) if band else None,
                wien_b_um_k=F.wien_constant_um_k(), unit="W m⁻² sr⁻¹ µm⁻¹",
                functions=["irsense.radiometry.planck_nu", "irsense.wyrmsight.formulas.spectral_radiance_um"])


def lesson(campaign: M.Campaign, ls: M.Lesson) -> dict:
    sections = []
    for s in ls.sections:
        if s.kind == "text":
            sections.append(dict(kind="text", text=fill(s.text.text)))
        elif s.kind == "plot":
            sections.append(dict(kind="plot", plot=s.ref, args=dict(s.args)))
        else:
            sections.append(dict(kind=s.kind, equation=equation_card(campaign.equations[s.ref])))
    return dict(id=ls.id, chapter=ls.chapter, title=ls.title, mentor=ls.mentor, story=fill(ls.story.text),
                teaches=[dict(id=c, name=campaign.concepts[c].name) for c in ls.teaches], sections=sections)


# ----------------------------------------------------------------------------- codex
CODEX_BANDS = ("MWIR", "LWIR")


def codex(campaign: M.Campaign, entry_id: str) -> dict:
    """A breed's codex page: its note (game assumptions, said so), and engine figures for the IRST page's grey body:
    the Planck curve against a blackbody at the same temperature, the peak, and the share of the glow in each band
    preset (game design doc, "Codex"). Raises KeyError for an unknown id."""
    import numpy as np
    from ..bands import BAND_PRESETS
    b = campaign.breeds[entry_id]
    src = (b.overrides.get("irst") or {}).get("source") or {}
    t = src.get("temperature_k")
    out = dict(id=b.id, kind="breed", name=b.name, note=b.note,
               assumption="The breed's numbers are game assumptions to tune in playtesting, not measurements.")
    if t is None:
        return out | dict(figures=None)
    eps = float(src.get("emissivity", 1.0))
    lo, hi, n = SPECTRUM_GRID
    lam = np.geomspace(lo, hi, n)
    bb = F.spectral_radiance_um(lam, t)
    bands = []
    for name in CODEX_BANDS:
        ov = BAND_PRESETS[name]["overrides"]["band"]
        bands.append(dict(name=name, lambda_min_um=ov["lambda_min_um"], lambda_max_um=ov["lambda_max_um"],
                          share=F.band_emission_fraction(ov["lambda_min_um"], ov["lambda_max_um"], t)))
    richest = max(bands, key=lambda x: x["share"])["name"]
    figures = dict(temperature_k=t, emissivity=eps, area_m2=src.get("area_m2"), peak_um=F.peak_wavelength_um(t),
                   lam_um=[float(x) for x in lam], blackbody=[float(v) for v in bb], body=[float(eps * v) for v in bb],
                   unit="W m⁻² sr⁻¹ µm⁻¹", bands=bands, richest_band=richest,
                   why=(f"At {t:g} K the glow peaks near {F.peak_wavelength_um(t):.1f} µm, so {richest} holds more of it. "
                        "Holding more glow is not the same as seeing further: the air between decides that."),
                   functions=["irsense.wyrmsight.formulas.spectral_radiance_um", "irsense.wyrmsight.formulas.band_emission_fraction"])
    return out | dict(figures=figures)
