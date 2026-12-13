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


def equation_card(eq: M.Equation) -> dict:
    return dict(id=eq.id, name=eq.name, concept=eq.concept, latex=eq.latex, plain=eq.plain,
                symbols=[dict(symbol=s, meaning=fill(m)) for s, m in eq.symbols],
                card=fill(eq.card.text) if eq.card else None,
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
            out.append(dict(tier=tier, text=f"{eq.name}: {fill(eq.plain)}.{card}", equation=equation_card(eq)))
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
    return out
