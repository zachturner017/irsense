"""Read and validate the Wyrmsight campaign data (YAML and markdown under ``data/``) into :mod:`.model` objects.

Every problem is reported as an :class:`Issue` with its file and line, so ``irsense wyrmsight check`` can list them all
at once. Errors make :func:`load_campaign` raise :class:`ContentError`; warnings (values still ``PLACEHOLDER``) do not.

What is checked: the schema of every file (unknown keys refused), references between chapters, puzzles, Provings,
change requests, mentors, breeds and regions; every unlocked key against the page's control schema and every preset
choice against ``bands.BAND_PRESETS``; every override block (base, steps, breeds, regions) by building the page
config with it, so a value the explorer would refuse is refused here; puzzle limits inside the schema's hard limits;
reference and must-fail designs as legal moves; plot ids, explainer keys and lexicon keys.

Teaching rules (Zach's teaching principles, PLAN.md W25-W30): every puzzle and lesson has a story opening; every
puzzle names the concepts it ``teaches`` and the equations it ``needs``, with a ``support`` entry the equation can give
for each; hints form a ladder (nudge, equation, worked example, first step); an estimate names its method; in play
order, a concept must be introduced by a lesson before any puzzle practises it. The Prologue (chapter 0) has no Proving
and only ungraded steps.
"""
from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from ..bands import BAND_PRESETS
from ..guided import merge
from . import model as M

DATA_DIR = Path(__file__).resolve().parent / "data"
CAMPAIGN_FILE = "campaign.yaml"


# ----------------------------------------------------------------------------- issues
@dataclass(frozen=True)
class Issue:
    level: str          # "error" | "warning"
    file: str
    line: int | None
    path: str
    message: str

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        return f"{where}: {self.level}: {self.path + ': ' if self.path else ''}{self.message}"


class ContentError(ValueError):
    def __init__(self, issues: list[Issue]):
        self.issues = issues
        errs = [i for i in issues if i.level == "error"]
        super().__init__(f"{len(errs)} error(s) in Wyrmsight content:\n" + "\n".join(str(i) for i in errs))


# ----------------------------------------------------------------------------- page schemas and presets
def _crystal_presets() -> dict:
    """Chapter 4's crystal family (data/crystals.yaml): a band preset's block, or an override block of its own."""
    doc = yaml.safe_load((DATA_DIR / "crystals.yaml").read_text(encoding="utf-8"))
    out = {}
    for name, c in doc["crystals"].items():
        ov = copy.deepcopy(BAND_PRESETS[c["from_band"]]["overrides"]) if "from_band" in c else {}
        out[name] = dict(label=name, enabled=True, overrides=merge(ov, copy.deepcopy(c.get("overrides", {}))))
    return out


PRESETS = {"band": {k: v for k, v in BAND_PRESETS.items() if v["enabled"]}, "crystal": _crystal_presets()}


@lru_cache(maxsize=None)
def page_controls(page: str) -> dict[str, dict]:
    """Control-schema entries of a page, by key (the same schema the explorer's controls are generated from)."""
    if page == "irst":
        from ..irst_config import irst_control_schema
        controls = irst_control_schema()["controls"]
    else:
        from ..config import control_schema
        controls = control_schema()["controls"]
    return {c["key"]: c for c in controls}


def page_config(page: str, overrides: dict | None = None):
    """The page's default config with ``overrides`` applied and validated (raises ``ValueError``)."""
    if page == "irst":
        from ..irst_config import IrstConfig
        return IrstConfig().with_overrides(copy.deepcopy(overrides or {}))
    from ..config import Config
    return Config().with_overrides(copy.deepcopy(overrides or {}))


def preset_overrides(family: str, name: str) -> dict:
    """The full override block of a preset (a band choice sets band and detector together)."""
    return copy.deepcopy(PRESETS[family][name]["overrides"])


def _set_path(d: dict, dotted: str, value: Any) -> None:
    *head, last = dotted.split(".")
    for k in head:
        d = d.setdefault(k, {})
    d[last] = value


def candidate_overrides(puzzle: M.Puzzle, candidate: dict) -> dict:
    """Overrides for a candidate design: presets expanded to their full blocks, keys set by path (presets first)."""
    out: dict = {}
    by_id = puzzle.unlocked_by_id()
    for uid, v in candidate.items():
        if by_id[uid].preset:
            out = merge(out, preset_overrides(by_id[uid].preset, v))
    for uid, v in candidate.items():
        if by_id[uid].key:
            _set_path(out, by_id[uid].key, v)
    return out


def candidate_problems(puzzle: M.Puzzle, candidate: dict) -> list[str]:
    """Why a candidate is not a legal move for ``puzzle`` (empty when it is). PLACEHOLDER values are skipped."""
    out = []
    by_id = puzzle.unlocked_by_id()
    for uid, v in candidate.items():
        u = by_id.get(uid)
        if u is None:
            out.append(f"'{uid}' is not unlocked in this puzzle")
            continue
        if M.is_placeholder(v):
            continue
        if u.choices is not None and v not in u.choices:
            out.append(f"{uid} = {v!r} is not one of {list(u.choices)}")
        if u.key and isinstance(v, (int, float)) and not isinstance(v, bool):
            if (u.min is not None and v < u.min) or (u.max is not None and v > u.max):
                out.append(f"{uid} = {v} is outside the puzzle limits [{u.min}, {u.max}]")
    return out


# ----------------------------------------------------------------------------- YAML with line numbers
def _line_index(text: str) -> dict[tuple, int]:
    """Map from a key path (tuple of keys and list indices) to its 1-based line in the YAML text."""
    idx: dict[tuple, int] = {}

    def walk(node, path):
        idx[path] = node.start_mark.line + 1
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                walk(v, path + (k.value,))
                idx.setdefault(path + (k.value,), k.start_mark.line + 1)
        elif isinstance(node, yaml.SequenceNode):
            for i, v in enumerate(node.value):
                walk(v, path + (i,))
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if root is not None:
        walk(root, ())
    return idx


class _Ctx:
    """Issue collector bound to the file being read."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.issues: list[Issue] = []
        self.file = ""
        self.lines: dict[tuple, int] = {}

    def read(self, rel: str) -> Any:
        p = self.data_dir / rel
        self.file = rel
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as e:
            self.lines = {}
            self.error((), f"cannot read file ({e.strerror})")
            return None
        try:
            self.lines = _line_index(text)
            return yaml.safe_load(text)
        except yaml.YAMLError as e:
            self.lines = {}
            mark = getattr(e, "problem_mark", None)
            self.issues.append(Issue("error", rel, mark.line + 1 if mark else None, "", f"invalid YAML: {e}"))
            return None

    def _line(self, path: tuple) -> int | None:
        for i in range(len(path), -1, -1):
            if path[:i] in self.lines:
                return self.lines[path[:i]]
        return None

    def error(self, path: tuple, msg: str) -> None:
        self.issues.append(Issue("error", self.file, self._line(path), _fmt(path), msg))

    def warn(self, path: tuple, msg: str) -> None:
        self.issues.append(Issue("warning", self.file, self._line(path), _fmt(path), msg))

    def where(self, path: tuple) -> str:
        line = self._line(path)
        return f"{self.file}:{line}" if line else self.file


def _fmt(path: tuple) -> str:
    s = ""
    for p in path:
        s += f"[{p}]" if isinstance(p, int) else (f".{p}" if s else str(p))
    return s


# ----------------------------------------------------------------------------- small readers
def _mapping(ctx: _Ctx, d: Any, path: tuple, required: set, optional: set) -> dict | None:
    if not isinstance(d, dict):
        ctx.error(path, f"expected a mapping, got {type(d).__name__}")
        return None
    for k in sorted(required - d.keys()):
        ctx.error(path, f"missing key '{k}'")
    for k in sorted(d.keys() - required - optional, key=str):
        ctx.error(path + (k,), f"unknown key '{k}'")
    return d


def _str(ctx, d, k, path, default=None, required=True) -> str | None:
    v = d.get(k, default)
    if v is None and not required:
        return None
    if not isinstance(v, str) or not v.strip():
        ctx.error(path + (k,), "expected a non-empty string")
        return default if isinstance(default, str) else ""
    return v


def _str_list(ctx, d, k, path) -> tuple[str, ...]:
    v = d.get(k) or []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        ctx.error(path + (k,), "expected a list of strings")
        return ()
    return tuple(v)


def _value(ctx, v, path, *, positive=False) -> Any:
    """A number or the PLACEHOLDER token (warned)."""
    if v == M.PLACEHOLDER_TOKEN:
        ctx.warn(path, "PLACEHOLDER: to be set from engine runs (solve/freeze)")
        return M.PLACEHOLDER
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        ctx.error(path, f"expected a number or {M.PLACEHOLDER_TOKEN}, got {v!r}")
        return M.PLACEHOLDER
    if positive and v <= 0:
        ctx.error(path, "must be positive")
    return float(v)


def _text(ctx, v, path) -> M.Text:
    if isinstance(v, str) and v.strip():
        return M.Text(v.strip())
    if isinstance(v, dict) and set(v) == {"story"} and isinstance(v["story"], str):
        p = ctx.data_dir / "story" / f"{v['story']}.md"
        if not p.is_file():
            ctx.error(path, f"story text '{v['story']}' not found (expected story/{v['story']}.md)")
            return M.Text("", v["story"])
        return M.Text(p.read_text(encoding="utf-8").strip(), v["story"])
    ctx.error(path, "expected text, or {story: <id>}")
    return M.Text("")


def _overrides(ctx, page, d, path, what) -> dict:
    if d is None:
        return {}
    if not isinstance(d, dict):
        ctx.error(path, "expected a mapping of config overrides")
        return {}
    try:
        page_config(page, d)
    except (ValueError, TypeError, KeyError) as e:
        ctx.error(path, f"{what} is not a valid {page} configuration: {e}")
    return d


# ----------------------------------------------------------------------------- library files
def _read_library(ctx: _Ctx, rel: str, kind: str, cls) -> dict:
    data = ctx.read(rel)
    out: dict = {}
    if data is None:
        return out
    if not isinstance(data, dict) or set(data) != {kind}:
        ctx.error((), f"expected a single top-level key '{kind}'")
        return out
    for i, e in enumerate(data[kind] or []):
        path = (kind, i)
        if _mapping(ctx, e, path, {"id", "name", "note", "overrides"}, set()) is None:
            continue
        ov = e.get("overrides")
        if not isinstance(ov, dict) or not ov or not set(ov) <= set(M.PAGES):
            ctx.error(path + ("overrides",), f"expected overrides per page ({', '.join(M.PAGES)})")
            ov = {}
        for page, block in ov.items():
            _overrides(ctx, page, block, path + ("overrides", page), f"{kind[:-1]} '{e.get('id')}'")
        if e.get("id") in out:
            ctx.error(path + ("id",), f"duplicate id '{e['id']}'")
        out[e.get("id")] = cls(id=_str(ctx, e, "id", path), name=_str(ctx, e, "name", path),
                               note=_str(ctx, e, "note", path), overrides=ov)
    return out


def _read_lexicon(ctx: _Ctx, rel: str) -> tuple[M.LexiconEntry, ...]:
    data = ctx.read(rel)
    if data is None:
        return ()
    if not isinstance(data, dict) or set(data) != {"lexicon"}:
        ctx.error((), "expected a single top-level key 'lexicon'")
        return ()
    out, terms = [], set()
    for i, e in enumerate(data["lexicon"] or []):
        path = ("lexicon", i)
        if _mapping(ctx, e, path, {"term", "real"}, {"key", "preset", "concept", "output", "page", "note"}) is None:
            continue
        kinds = [k for k in ("key", "preset", "concept", "output") if e.get(k)]
        if len(kinds) != 1:
            ctx.error(path, "exactly one of key, preset, concept: true or output is required")
        page = e.get("page")
        if page is not None and page not in M.PAGES:
            ctx.error(path + ("page",), f"page must be one of {M.PAGES}")
            page = None
        if e.get("key"):
            pages = [page] if page else list(M.PAGES)
            if not any(e["key"] in page_controls(p) for p in pages):
                ctx.error(path + ("key",), f"'{e['key']}' is not a control of the {' or '.join(pages)} page")
        if e.get("preset") and e["preset"] not in PRESETS:
            ctx.error(path + ("preset",), f"unknown preset family '{e['preset']}'")
        if e.get("output") and e["output"] not in M.METRICS:
            ctx.error(path + ("output",), f"unknown engine output '{e['output']}' (metric vocabulary: {sorted(M.METRICS)})")
        term = _str(ctx, e, "term", path)
        if term in terms:
            ctx.error(path + ("term",), f"duplicate term '{term}'")
        terms.add(term)
        out.append(M.LexiconEntry(term=term, real=_str(ctx, e, "real", path), key=e.get("key"), preset=e.get("preset"),
                                  concept=bool(e.get("concept")), output=e.get("output"), page=page, note=e.get("note")))
    return tuple(out)


def _read_concepts(ctx: _Ctx, rel: str) -> dict:
    data = ctx.read(rel)
    out: dict = {}
    if data is None:
        return out
    if not isinstance(data, dict) or set(data) != {"concepts"}:
        ctx.error((), "expected a single top-level key 'concepts'")
        return out
    for i, c in enumerate(data["concepts"] or []):
        path = ("concepts", i)
        if _mapping(ctx, c, path, {"id", "name", "text"}, set()) is None:
            continue
        cid = _str(ctx, c, "id", path)
        if cid in out:
            ctx.error(path + ("id",), f"duplicate concept '{cid}'")
        out[cid] = M.Concept(id=cid, name=_str(ctx, c, "name", path), text=_text(ctx, c.get("text"), path + ("text",)))
    return out


def _read_equations(ctx: _Ctx, rel: str, concepts: dict) -> dict:
    from .formulas import FORMULAS
    data = ctx.read(rel)
    out: dict = {}
    if data is None:
        return out
    if not isinstance(data, dict) or set(data) != {"equations"}:
        ctx.error((), "expected a single top-level key 'equations'")
        return out
    for i, e in enumerate(data["equations"] or []):
        path = ("equations", i)
        if _mapping(ctx, e, path, {"id", "name", "concept", "formula", "latex", "plain", "symbols"},
                    {"card", "derivation", "worked_example"}) is None:
            continue
        eid = _str(ctx, e, "id", path)
        if eid in out:
            ctx.error(path + ("id",), f"duplicate equation '{eid}'")
        if e.get("concept") not in concepts:
            ctx.error(path + ("concept",), f"unknown concept '{e.get('concept')}'")
        formula = e.get("formula")
        if formula not in FORMULAS:
            ctx.error(path + ("formula",), f"'{formula}' is not a formula in formulas.py ({sorted(FORMULAS)})")
        sy = e.get("symbols")
        if not isinstance(sy, dict) or not sy or not all(isinstance(k, str) and isinstance(v, str) for k, v in sy.items()):
            ctx.error(path + ("symbols",), "expected a mapping of symbol to its meaning")
            sy = {}
        latex = e.get("latex") if isinstance(e.get("latex"), str) else ""
        for k in sy:
            if k not in latex:
                ctx.error(path + ("symbols", k), f"symbol '{k}' is not written as it appears in latex '{latex}'")
        card = _text(ctx, e["card"], path + ("card",)) if "card" in e else None
        steps = []
        der = e.get("derivation") or []
        if not isinstance(der, list):
            ctx.error(path + ("derivation",), "expected a list of steps")
            der = []
        for j, st in enumerate(der):
            sp = path + ("derivation", j)
            if _mapping(ctx, st, sp, {"text"}, {"calc"}) is not None:
                steps.append(M.DerivationStep(text=_text(ctx, st.get("text"), sp + ("text",)), calc=st.get("calc")))
        we = None
        if "worked_example" in e:
            wp = path + ("worked_example",)
            w = e["worked_example"]
            if _mapping(ctx, w, wp, {"given", "text"}, set()) is not None:
                given = w.get("given")
                names = set(FORMULAS[formula][1]) if formula in FORMULAS else set()
                if not isinstance(given, dict) or set(given) != names or not all(
                        isinstance(v, (int, float)) and not isinstance(v, bool) for v in given.values()):
                    ctx.error(wp + ("given",), f"give a number for each argument of {formula}: {sorted(names)}")
                    given = {}
                else:
                    from .formulas import evaluate
                    try:
                        evaluate(formula, given)
                    except (ValueError, ZeroDivisionError) as err:
                        ctx.error(wp + ("given",), f"the worked example cannot be evaluated: {err}")
                we = M.WorkedExample(given=dict(given), text=_text(ctx, w.get("text"), wp + ("text",)))
        out[eid] = M.Equation(id=eid, name=_str(ctx, e, "name", path), concept=e.get("concept"), formula=formula,
                              latex=_str(ctx, e, "latex", path), plain=_str(ctx, e, "plain", path),
                              symbols=tuple(sy.items()), card=card,
                              derivation=tuple(steps), worked_example=we)
        if not out[eid].supports():
            ctx.error(path, "an equation needs at least one of card, derivation or worked_example")
    return out


# ----------------------------------------------------------------------------- puzzles
_PUZZLE_REQUIRED = {"id", "type", "page", "title", "mentor", "story", "brief", "teaches"}
_PUZZLE_OPTIONAL = {"use", "base", "unlocked", "steps", "answer", "requirement", "stars", "debrief", "locks",
                    "depends_on", "reopened_by", "hints", "test", "predict", "needs", "support", "method", "graded",
                    "solve", "handoff"}


def _resolve_uses(ctx, lib, page, uses, path) -> dict:
    out: dict = {}
    for i, u in enumerate(uses):
        kind, _, name = u.partition(":")
        if kind == "mount" and name:
            # the drake that carries the instrument, when it is not the one hunted (Chapter 4): it sets the carry
            # limit only, so it adds no overrides; its limit is checked against economy.yaml by _check_carry
            continue
        table = lib.get(kind)
        if table is None or not name:
            ctx.error(path + (i,), f"'{u}' must be breed:<id>, region:<id>, setting:<id> or mount:<id>")
            continue
        item = table.get(name)
        if item is None:
            ctx.error(path + (i,), f"unknown {kind} '{name}'")
            continue
        if page not in item.overrides:
            ctx.error(path + (i,), f"{kind} '{name}' has no overrides for the {page} page")
            continue
        out = merge(out, copy.deepcopy(item.overrides[page]))
    return out


def _read_steps(ctx, lib, page, raw, path) -> tuple[M.Step, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        ctx.error(path, "expected a list of steps")
        return ()
    steps, labels = [], set()
    for i, s in enumerate(raw):
        sp = path + (i,)
        if _mapping(ctx, s, sp, {"label"}, {"use", "overrides"}) is None:
            continue
        label = _str(ctx, s, "label", sp)
        if label in labels:
            ctx.error(sp + ("label",), f"duplicate step label '{label}'")
        labels.add(label)
        uses = _str_list(ctx, s, "use", sp)
        ov = merge(_resolve_uses(ctx, lib, page, uses, sp + ("use",)),
                   _overrides(ctx, page, s.get("overrides"), sp + ("overrides",), f"step '{label}'"))
        steps.append(M.Step(label=label, uses=uses, overrides=ov))
    return tuple(steps)


def _read_unlocked(ctx, page, raw, path) -> tuple[M.Unlocked, ...]:
    out, ids = [], set()
    controls = page_controls(page)
    for i, u in enumerate(raw or []):
        up = path + (i,)
        if _mapping(ctx, u, up, set(), {"key", "preset", "choices", "min", "max"}) is None:
            continue
        key, preset = u.get("key"), u.get("preset")
        if bool(key) == bool(preset):
            ctx.error(up, "exactly one of key or preset is required")
            continue
        choices = u.get("choices")
        if choices is not None and (not isinstance(choices, list) or len(choices) < 2):
            ctx.error(up + ("choices",), "choices must list at least two values")
            choices = None
        lo, hi = u.get("min"), u.get("max")
        if preset:
            if preset not in PRESETS:
                ctx.error(up + ("preset",), f"unknown preset family '{preset}' (known: {sorted(PRESETS)})")
            else:
                if choices is None:
                    ctx.error(up, "a preset needs choices")
                for j, c in enumerate(choices or []):
                    if c not in PRESETS[preset]:
                        ctx.error(up + ("choices", j), f"'{c}' is not an enabled {preset} preset ({sorted(PRESETS[preset])})")
            if lo is not None or hi is not None:
                ctx.error(up, "min and max do not apply to a preset")
        else:
            c = controls.get(key)
            if c is None:
                ctx.error(up + ("key",), f"'{key}' is not a control of the {page} page")
            else:
                if c["type"] == "enum":
                    for j, v in enumerate(choices or []):
                        if v not in c["choices"]:
                            ctx.error(up + ("choices", j), f"'{v}' is not a value of {key} ({c['choices']})")
                elif c["type"] in ("float", "int", "float_or_choice"):     # float_or_choice: its number (integration time)
                    if choices is not None:
                        ctx.error(up + ("choices",), "a numeric control takes min and max, not choices")
                    for name, v in (("min", lo), ("max", hi)):
                        if v is None:
                            ctx.error(up, f"a numeric control needs puzzle limits (missing {name})")
                        elif isinstance(v, bool) or not isinstance(v, (int, float)):
                            ctx.error(up + (name,), "expected a number")
                        else:
                            hmin, hmax = c.get("min"), c.get("max")
                            if (hmin is not None and (v < hmin or (v == hmin and c.get("exclusive_min")))) or (hmax is not None and v > hmax):
                                ctx.error(up + (name,), f"{v} is outside the schema's hard limits [{hmin}, {hmax}] for {key}")
                    if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and lo >= hi:
                        ctx.error(up, "min must be below max")
                else:
                    ctx.error(up + ("key",), f"{key} has type {c['type']}; only numeric and enum controls can be unlocked")
        uid = key or preset
        if uid in ids:
            ctx.error(up, f"'{uid}' is unlocked twice")
        ids.add(uid)
        out.append(M.Unlocked(key=key, preset=preset, choices=tuple(choices) if choices else None,
                              min=float(lo) if isinstance(lo, (int, float)) else None,
                              max=float(hi) if isinstance(hi, (int, float)) else None))
    return tuple(out)


def _read_args(ctx, metric, raw, path, step_labels) -> dict:
    want = set(M.METRICS[metric]["args"])
    args = raw or {}
    if not isinstance(args, dict):
        ctx.error(path, "expected a mapping of metric arguments")
        return {}
    if set(args) != want:
        ctx.error(path, f"{metric} takes arguments {sorted(want) or 'none'}, got {sorted(args) or 'none'}")
    if metric == "range_pd90_ratio":
        for k in ("num", "den"):
            if k in args and args[k] not in step_labels:
                ctx.error(path + (k,), f"'{args[k]}' is not a step label of this puzzle")
    else:
        for k, v in args.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                ctx.error(path + (k,), "expected a number")
    return dict(args)


MAX_REASONS = 4


def _read_reasons(ctx, raw, path) -> tuple:
    if raw is None:
        return ()
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_REASONS:
        ctx.error(path, f"reasons takes a list of 1 to {MAX_REASONS} options")
        return ()
    out, seen = [], set()
    for j, r in enumerate(raw):
        rp = path + (j,)
        if _mapping(ctx, r, rp, {"id", "text", "note"}, set()) is None:
            continue
        rid = _str(ctx, r, "id", rp)
        if rid in seen:
            ctx.error(rp + ("id",), f"duplicate reason id {rid!r}")
        seen.add(rid)
        out.append(M.Reason(id=rid, text=_text(ctx, r.get("text"), rp + ("text",)), note=_text(ctx, r.get("note"), rp + ("note",))))
    return tuple(out)


def _read_prediction(ctx, raw, path, answer_ids=()) -> M.Prediction:
    if raw == "none":       # a pure calculation: nothing to predict (UX item 2)
        return M.Prediction("none", M.Text(""))
    if _mapping(ctx, raw, path, {"kind", "prompt"}, {"choices", "unit", "resolve", "reasons"}) is None:
        return M.Prediction("choice", M.Text(""))
    kind = raw.get("kind")
    if kind not in M.PREDICTION_KINDS or kind == "none":
        ctx.error(path + ("kind",), f"kind must be one of {M.PREDICTION_KINDS[:-1]} (or write predict: none)")
    choices = raw.get("choices")
    if kind == "direction" and choices is None:
        choices = ["up", "down", "about the same"]
    if kind in ("choice", "direction") and (not isinstance(choices, list) or len(choices) < 2):
        ctx.error(path + ("choices",), "a choice prediction needs at least two choices")
        choices = None
    if kind == "number" and choices is not None:
        ctx.error(path + ("choices",), "a number prediction takes no choices")
    resolve = None
    rv = raw.get("resolve")
    if rv is not None:
        rp = path + ("resolve",)
        if not isinstance(rv, dict) or len(rv) != 1 or next(iter(rv)) not in M.RESOLVE_KINDS:
            ctx.error(rp, f"resolve takes one of {M.RESOLVE_KINDS}")
        elif next(iter(rv)) == "nearest_hour":
            # {nearest_hour: {answer: <interval answer id>, hours: {choice: hour of day}}}: the right choice is the one
            # whose hour lies nearest (round the clock) to an engine crossover hour
            spec = rv["nearest_hour"]
            hp = rp + ("nearest_hour",)
            hours = spec.get("hours") if isinstance(spec, dict) else None
            if (not isinstance(spec, dict) or set(spec) != {"answer", "hours"} or not isinstance(hours, dict)
                    or set(hours) != set(choices or ()) or not all(_num(h) and 0 <= h < 24 for h in hours.values())):
                ctx.error(hp, "nearest_hour takes answer: <id> and hours: {choice: hour 0-24} for every choice")
            elif spec["answer"] not in answer_ids:
                ctx.error(hp + ("answer",), f"answer must be among {sorted(answer_ids)}")
            else:
                resolve = dict(kind="nearest_hour", answer=spec["answer"], hours={k: float(v) for k, v in hours.items()})
        elif next(iter(rv)) == "reference_choice":
            # {reference_choice: <unlocked id>}: the right choice is the frozen reference design's value for that
            # control (set by solve/freeze from engine runs); checked against the unlocked controls by the puzzle reader
            uid = rv["reference_choice"]
            if not isinstance(uid, str):
                ctx.error(rp + ("reference_choice",), "reference_choice names an unlocked control id")
            else:
                resolve = dict(kind="reference_choice", control=uid)
        elif next(iter(rv)) == "best_at_step":
            # {best_at_step: {control: <unlocked id>, step: <label>}}: the right choice is the control's choice with the
            # longest reach (Pd 0.9) at that step; checked against the unlocked controls and steps by the puzzle reader
            spec = rv["best_at_step"]
            if not isinstance(spec, dict) or set(spec) != {"control", "step"} or not all(isinstance(v, str) for v in spec.values()):
                ctx.error(rp + ("best_at_step",), "best_at_step takes control: <unlocked id> and step: <step label>")
            else:
                resolve = dict(kind="best_at_step", **spec)
        elif next(iter(rv)) == "trend":
            # {trend: {control: <unlocked id>, same_within: <fraction>}}: a direction prediction, decided by the reach at
            # the control's lowest and highest allowed values; same_within is a game rule for "about the same"
            spec = rv["trend"]
            if isinstance(spec, dict) and spec.get("metric", "range_pd90_km") in ("range_pd90_km", "revisit_s"):
                metric = spec.get("metric", "range_pd90_km")
                spec = {k: v for k, v in spec.items() if k != "metric"}
            else:
                metric = None
            if (metric is None or kind != "direction" or not isinstance(spec, dict) or set(spec) != {"control", "same_within"}
                    or not isinstance(spec.get("control"), str) or not (_num(spec.get("same_within")) and 0 < spec["same_within"] < 1)):
                ctx.error(rp + ("trend",), "trend takes control: <unlocked id>, same_within: a fraction and optionally metric "
                          "(range_pd90_km or revisit_s), on a direction prediction")
            else:
                resolve = dict(kind="trend", control=spec["control"], same_within=float(spec["same_within"]), metric=metric)
        elif next(iter(rv)) == "compare_answer":
            # {compare_answer: {answer: <id>, than: <config key>, below: <choice>, above: <choice>}}: the right choice
            # is whether the engine's answer is below or above the value of a config key in the puzzle's base (for
            # example the blur spot against the pixel pitch); the key is checked by the puzzle reader
            spec = rv["compare_answer"]
            if (not isinstance(spec, dict) or set(spec) != {"answer", "than", "below", "above"}
                    or {spec.get("below"), spec.get("above")} != set(choices or ()) or not isinstance(spec.get("than"), str)):
                ctx.error(rp + ("compare_answer",), "compare_answer takes answer, than: <config key>, and below/above naming both choices")
            elif spec["answer"] not in answer_ids:
                ctx.error(rp + ("compare_answer", "answer"), f"answer must be among {sorted(answer_ids)}")
            else:
                resolve = dict(kind="compare_answer", **{k: str(v) for k, v in spec.items()})
        elif next(iter(rv)) == "swapc_scale":
            # {swapc_scale: {control, at, factor, part, map: {choice: ratio}}}: the right choice is the ratio nearest
            # (in log) to how the SWaP-C weight of ``part`` grows when the control goes from ``at`` to ``at * factor``
            # (economy.py; a game rule, not physics)
            spec = rv["swapc_scale"]
            mp = spec.get("map") if isinstance(spec, dict) else None
            if (not isinstance(spec, dict) or set(spec) != {"control", "at", "factor", "part", "map"} or not isinstance(mp, dict)
                    or set(mp) != set(choices or ()) or not all(_num(v) and v > 0 for v in mp.values())
                    or not (_num(spec.get("at")) and spec["at"] > 0) or not (_num(spec.get("factor")) and spec["factor"] > 1)
                    or spec.get("part") not in ("glass", "barrel", "body", "gimbal", "cooler")):
                ctx.error(rp + ("swapc_scale",), "swapc_scale takes control, at, factor > 1, part, and map: {choice: ratio} for every choice")
            else:
                resolve = dict(kind="swapc_scale", control=spec["control"], at=float(spec["at"]), factor=float(spec["factor"]),
                               part=spec["part"], map={k: float(v) for k, v in mp.items()})
        elif next(iter(rv)) == "verdict":
            # {verdict: {pass: <choice>, fail: <choice>}}: the right choice is whether the design under test holds
            spec = rv["verdict"]
            if not isinstance(spec, dict) or set(spec) != {"pass", "fail"} or not set(spec.values()) <= set(choices or ()):
                ctx.error(rp + ("verdict",), "verdict takes pass: <choice> and fail: <choice>")
            else:
                resolve = dict(kind="verdict", **{k: str(v) for k, v in spec.items()})
        else:
            rkind, mp = next(iter(rv.items()))
            if not isinstance(mp, dict) or set(mp) != set(choices or ()):
                ctx.error(rp + (rkind,), "map every prediction choice to an answer id")
            elif not set(mp.values()) <= set(answer_ids):
                ctx.error(rp + (rkind,), f"answer ids must be among {sorted(answer_ids)}")
            else:
                resolve = dict(kind=rkind, map=dict(mp))
    return M.Prediction(kind=kind, prompt=_text(ctx, raw.get("prompt"), path + ("prompt",)),
                        choices=tuple(choices) if choices else None, unit=raw.get("unit"), resolve=resolve,
                        reasons=_read_reasons(ctx, raw.get("reasons"), path + ("reasons",)))


def _read_support(ctx, raw, path, needs) -> dict:
    """``support: {equation id: [card | derivation | worked_example, ...]}``; availability is checked in :func:`check`."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        ctx.error(path, "expected a mapping of equation id to support kinds")
        return {}
    out = {}
    for eq, kinds in raw.items():
        if eq not in needs:
            ctx.error(path + (eq,), f"'{eq}' is supported but not in needs")
        if isinstance(kinds, str):
            kinds = [kinds]
        if not isinstance(kinds, list) or not kinds or not all(k in M.SUPPORT_KINDS for k in kinds):
            ctx.error(path + (eq,), f"expected one or more of {M.SUPPORT_KINDS}")
            continue
        out[eq] = tuple(kinds)
    for eq in needs:
        if eq not in out:
            ctx.error(path, f"the puzzle needs '{eq}' but gives no support for it (a card, derivation or worked example), principle 2")
    return out


def _read_hints(ctx, raw, path, needs, ptype) -> M.HintLadder:
    """The hint ladder (principle 3): nudge, equation, worked example, first step."""
    if raw is None:
        if ptype != "proving":
            ctx.error(path, "a puzzle needs a hint ladder (at least a nudge and a first step)")
        return M.HintLadder()
    if _mapping(ctx, raw, path, set(), set(M.HINT_TIERS)) is None:
        return M.HintLadder()
    nudge = _text(ctx, raw["nudge"], path + ("nudge",)) if "nudge" in raw else None
    first = _text(ctx, raw["first_step"], path + ("first_step",)) if "first_step" in raw else None
    eq, we = raw.get("equation"), raw.get("worked_example")
    if nudge is None or first is None:
        ctx.error(path, "the ladder starts with a nudge and ends with the first step of this problem")
    if needs:
        if eq is None or we is None:
            ctx.error(path, "a puzzle that needs an equation climbs all four tiers: nudge, equation, worked_example, first_step")
    for tier, v in (("equation", eq), ("worked_example", we)):
        if v is not None and v not in needs:
            ctx.error(path + (tier,), f"'{v}' must be an equation this puzzle needs ({list(needs)})")
    return M.HintLadder(nudge=nudge, equation=eq, worked_example=we, first_step=first)


def _read_solve(ctx, raw, path, ptype, unlocked, reqs) -> dict | None:
    """``solve: {rule: split | at | reference, ..., frozen_with: <model version> | PLACEHOLDER}`` (PLAN.md W32)."""
    if raw is None:
        return None
    if _mapping(ctx, raw, path, {"rule", "frozen_with"}, {"design", "points", "objective", "slack"}) is None:
        return None
    rule = raw.get("rule")
    if rule not in M.SOLVE_RULES:
        ctx.error(path + ("rule",), f"rule must be one of {M.SOLVE_RULES}")
        return None
    if not reqs:
        ctx.error(path, "solve sets one requirement")
    elif any(M.is_placeholder(r.value) for r in reqs[1:]):
        # the first requirement is solved; any others are fixed authoring values (Chapter 4's no-overflow rule)
        ctx.error(path, "solve sets the first requirement only; the others must be fixed values")
    out = dict(rule=rule)
    fw = raw.get("frozen_with")
    if fw == M.PLACEHOLDER_TOKEN:
        ctx.warn(path + ("frozen_with",), "PLACEHOLDER: to be set from engine runs (solve/freeze)")
        out["frozen_with"] = M.PLACEHOLDER
    elif isinstance(fw, str) and fw.strip():
        out["frozen_with"] = fw
    else:
        ctx.error(path + ("frozen_with",), "expected the model version the values were frozen with, or PLACEHOLDER")
    if rule == "split":
        if len(unlocked) != 1 or unlocked[0].choices is None:
            ctx.error(path + ("rule",), "split needs exactly one unlocked control with choices")
    elif rule == "at":
        num = [u for u in unlocked if u.key and u.choices is None]
        design = raw.get("design")
        if len(unlocked) != 1 or not num:
            ctx.error(path + ("rule",), "at needs exactly one unlocked numeric control")
        elif not isinstance(design, dict) or set(design) != {num[0].key} or not _num(design[num[0].key]):
            ctx.error(path + ("design",), f"at takes design: {{{num[0].key}: <value>}}")
        elif num[0].min is None or num[0].max is None:
            pass                                  # reported with the unlocked control (it needs puzzle limits)
        elif not num[0].min <= design[num[0].key] <= num[0].max:
            ctx.error(path + ("design",), "the design is outside the puzzle limits")
        else:
            out["design"] = dict(design)
        pts = raw.get("points", 10)
        if not isinstance(pts, int) or isinstance(pts, bool) or not 3 <= pts <= 25:
            ctx.error(path + ("points",), "points takes a whole number from 3 to 25")
        out["points"] = pts
        if raw.get("objective", "min") not in ("min", "max"):
            ctx.error(path + ("objective",), "objective is min or max")
        out["objective"] = raw.get("objective", "min")
    elif rule == "reference" and unlocked:
        ctx.error(path + ("rule",), "reference is for a puzzle with no unlocked controls (a Proving of earlier decisions)")
    if "slack" in raw:
        v = raw["slack"]
        if rule != "reference" or isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 0.5:
            ctx.error(path + ("slack",), "slack is a fraction between 0 and 0.5, for the reference rule only")
        else:
            out["slack"] = float(v)
    return out


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _read_method(ctx, raw, path, page) -> M.Method | None:
    if raw is None:
        return None
    if _mapping(ctx, raw, path, {"kind"}, {"args"}) is None:
        return None
    kind, args = raw.get("kind"), raw.get("args") or {}
    if kind not in M.METHOD_KINDS:
        ctx.error(path + ("kind",), f"kind must be one of {M.METHOD_KINDS}")
        return None
    ap = path + ("args",)
    if kind == "slice_table":
        need = {"temperature_k", "from_um", "to_um", "step_um"}
        if not isinstance(args, dict) or set(args) != need or not all(_num(v) for v in args.values()):
            ctx.error(ap, f"a slice table takes numbers {sorted(need)}")
        else:
            from .formulas import emission_slices
            try:
                emission_slices(**{k: float(v) for k, v in args.items()})
            except ValueError as e:
                ctx.error(ap, str(e))
    elif kind == "spectrum_plot":
        t = args.get("temperatures_k") if isinstance(args, dict) else None
        if set(args) != {"temperatures_k"} or not isinstance(t, list) or not t or not all(_num(x) and x > 0 for x in t):
            ctx.error(ap, "a spectrum plot takes temperatures_k: a list of positive temperatures")
    elif kind == "spec_sheet":
        # {rows: [{label, key, value}]}: values of the page's config keys the player works from (checked against the
        # reference ledger's design by tests/wyrmsight/test_content.py, so a sheet never disagrees with the design)
        # A row may instead name an engine output (M.SHEET_OUTPUTS: {label, output, value}, Chapter 4), and the sheet
        # may carry a title (default: the glass's data sheet).
        rows = args.get("rows") if isinstance(args, dict) else None
        controls = page_controls(page)
        if not isinstance(args, dict) or not {"rows"} <= set(args) <= {"rows", "title"} or not isinstance(rows, list) or not rows \
                or not isinstance(args.get("title", ""), str):
            ctx.error(ap, "a spec sheet takes rows: [{label, key, value}] and an optional title")
        else:
            for j, r in enumerate(rows):
                ok = isinstance(r, dict) and isinstance(r.get("label"), str) and _num(r.get("value")) and (
                    (set(r) == {"label", "key", "value"} and r.get("key") in controls)
                    or (set(r) == {"label", "output", "value"} and r.get("output") in M.SHEET_OUTPUTS))
                if not ok:
                    ctx.error(ap + ("rows", j), f"a row takes label, key (a {page} control) or output (one of "
                              f"{sorted(M.SHEET_OUTPUTS)}) and a number value")
    elif kind == "page_plot":
        if not isinstance(args, dict) or set(args) != {"plot"} or args.get("plot") not in M.PLOT_IDS[page]:
            ctx.error(ap, f"a page plot takes plot: one of {list(M.PLOT_IDS[page])}")
    return M.Method(kind=kind, args=dict(args) if isinstance(args, dict) else {})


def _read_lesson(ctx, raw, path, chapter_no, mentors) -> M.Lesson | None:
    if _mapping(ctx, raw, path, {"id", "title", "mentor", "story", "teaches", "before", "sections"}, {"builds_on"}) is None:
        return None
    mentor = raw.get("mentor")
    if mentor not in mentors:
        ctx.error(path + ("mentor",), f"unknown mentor '{mentor}'")
    teaches = _str_list(ctx, raw, "teaches", path)
    if not teaches:
        ctx.error(path + ("teaches",), "a lesson introduces at least one concept")
    sections = []
    if not isinstance(raw.get("sections"), list) or not raw["sections"]:
        ctx.error(path + ("sections",), "expected a non-empty list of sections")
    for j, sec in enumerate(raw.get("sections") or []):
        sp = path + ("sections", j)
        if not isinstance(sec, dict) or len(set(sec) & set(M.LESSON_SECTION_KINDS)) != 1:
            ctx.error(sp, f"a section is one of {M.LESSON_SECTION_KINDS}")
            continue
        kind = next(k for k in M.LESSON_SECTION_KINDS if k in sec)
        extra = set(sec) - {kind, "args"}
        if extra:
            ctx.error(sp, f"unknown keys {sorted(extra)}")
        if kind == "text":
            sections.append(M.LessonSection(kind="text", text=_text(ctx, sec["text"], sp + ("text",))))
            continue
        ref, args = sec[kind], sec.get("args") or {}
        if kind == "plot":
            if ref not in M.LESSON_PLOTS:
                ctx.error(sp + ("plot",), f"'{ref}' is not a lesson plot ({list(M.LESSON_PLOTS)})")
            t = args.get("temperatures_k") if isinstance(args, dict) else None
            if not isinstance(t, list) or not t or not all(_num(x) and x > 0 for x in t):
                ctx.error(sp + ("args",), "a spectrum plot takes temperatures_k: a list of positive temperatures")
        sections.append(M.LessonSection(kind=kind, ref=ref, args=dict(args) if isinstance(args, dict) else {}))
    return M.Lesson(id=_str(ctx, raw, "id", path), chapter=chapter_no, title=_str(ctx, raw, "title", path), mentor=mentor,
                    story=_text(ctx, raw.get("story"), path + ("story",)), teaches=teaches,
                    builds_on=_str_list(ctx, raw, "builds_on", path), sections=tuple(sections),
                    before=raw.get("before"), source=ctx.where(path))


def _read_puzzle(ctx, lib, raw, path, chapter_no, mentors) -> M.Puzzle | None:
    if _mapping(ctx, raw, path, _PUZZLE_REQUIRED, _PUZZLE_OPTIONAL) is None:
        return None
    pid = _str(ctx, raw, "id", path)
    ptype = raw.get("type")
    if ptype not in M.PUZZLE_TYPES:
        ctx.error(path + ("type",), f"type must be one of {M.PUZZLE_TYPES}")
    elif ptype in M.UNSUPPORTED_TYPES:
        ctx.error(path + ("type",), f"'{ptype}' puzzles cannot be graded yet: {M.UNSUPPORTED_TYPES[ptype]}")
    page = raw.get("page")
    if page not in M.PAGES:
        ctx.error(path + ("page",), f"page must be one of {M.PAGES}")
        return None
    mentor = _str(ctx, raw, "mentor", path)
    if mentor not in mentors:
        ctx.error(path + ("mentor",), f"unknown mentor '{mentor}'")

    uses = _str_list(ctx, raw, "use", path)
    base = merge(_resolve_uses(ctx, lib, page, uses, path + ("use",)),
                 _overrides(ctx, page, raw.get("base"), path + ("base",), "base"))
    try:
        page_config(page, base)
    except (ValueError, TypeError, KeyError) as e:
        ctx.error(path + ("base",), f"base with its uses is not a valid {page} configuration: {e}")
    unlocked = _read_unlocked(ctx, page, raw.get("unlocked"), path + ("unlocked",))
    steps = _read_steps(ctx, lib, page, raw.get("steps"), path + ("steps",))
    labels = {s.label for s in steps}
    for s, i in zip(steps, range(len(steps))):
        try:
            page_config(page, merge(base, s.overrides))
        except (ValueError, TypeError, KeyError) as e:
            ctx.error(path + ("steps", i), f"base plus step '{s.label}' is not a valid {page} configuration: {e}")

    reqs = []
    for i, r in enumerate(raw.get("requirement") or []):
        rp = path + ("requirement", i)
        if _mapping(ctx, r, rp, {"metric", "op", "value"}, {"args", "steps"}) is None:
            continue
        metric = r.get("metric")
        if metric not in M.REQUIREMENT_METRICS:
            ctx.error(rp + ("metric",), f"'{metric}' is not a requirement metric ({list(M.REQUIREMENT_METRICS)})")
            continue
        if page not in M.METRICS[metric]["pages"]:
            ctx.error(rp + ("metric",), f"{metric} is not available on the {page} page")
        if r.get("op") not in M.OPS:
            ctx.error(rp + ("op",), f"op must be one of {M.OPS}")
        rsteps = r.get("steps")
        if rsteps is not None:
            if not isinstance(rsteps, list) or not all(x in labels for x in rsteps):
                ctx.error(rp + ("steps",), f"steps must list step labels of this puzzle ({sorted(labels)})")
                rsteps = None
        reqs.append(M.Requirement(metric=metric, op=r.get("op"), value=_value(ctx, r.get("value"), rp + ("value",)),
                                  args=_read_args(ctx, metric, r.get("args"), rp + ("args",), labels),
                                  steps=tuple(rsteps) if rsteps else None))

    answers, aids = [], set()
    for i, a in enumerate(raw.get("answer") or []):
        ap = path + ("answer", i)
        if _mapping(ctx, a, ap, {"id", "kind", "metric", "prompt", "tolerance"}, {"args", "step", "unit"}) is None:
            continue
        metric = a.get("metric")
        if metric not in M.METRICS:
            ctx.error(ap + ("metric",), f"unknown metric '{metric}'")
            continue
        if page not in M.METRICS[metric]["pages"]:
            ctx.error(ap + ("metric",), f"{metric} is not available on the {page} page")
        if a.get("kind") not in M.ANSWER_KINDS:
            ctx.error(ap + ("kind",), f"kind must be one of {M.ANSWER_KINDS}")
        if (metric == "crossover_hours") != (a.get("kind") == "interval"):
            ctx.error(ap + ("kind",), "crossover_hours is answered as an interval; other metrics as a number")
        step = a.get("step")
        if M.METRICS[metric]["scope"] == "step":
            if step not in labels:
                ctx.error(ap + ("step",), f"{metric} is computed per step: name one of {sorted(labels)}")
        elif step is not None:
            ctx.error(ap + ("step",), f"{metric} does not take a step")
        tol = a.get("tolerance")
        tp = ap + ("tolerance",)
        if _mapping(ctx, tol, tp, set(), {"rel", "abs"}) is None or not tol:
            ctx.error(tp, "tolerance needs rel or abs")
            tolerance = M.Tolerance()
        else:
            tolerance = M.Tolerance(**{k: _value(ctx, v, tp + (k,), positive=True) for k, v in tol.items()})
        aid = _str(ctx, a, "id", ap)
        if aid in aids:
            ctx.error(ap + ("id",), f"duplicate answer id '{aid}'")
        aids.add(aid)
        answers.append(M.AnswerItem(id=aid, kind=a.get("kind"), metric=metric, prompt=_text(ctx, a.get("prompt"), ap + ("prompt",)),
                                    tolerance=tolerance, args=_read_args(ctx, metric, a.get("args"), ap + ("args",), labels),
                                    step=step, unit=a.get("unit")))

    st = raw.get("stars") or {}
    sp = path + ("stars",)
    stars = M.Stars()
    if _mapping(ctx, st, sp, set(), {"margin", "thrift"}) is not None:
        th = st.get("thrift")
        if th is not None and (not isinstance(th, list) or len(th) != 3
                               or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in th)
                               or not (th[0] > th[1] > th[2] > 0)):
            ctx.error(sp + ("thrift",), "thrift takes three falling cut-offs on spend / budget, all above 0")
            th = None
        mg = st.get("margin")
        if mg == M.PLACEHOLDER_TOKEN:
            ctx.warn(sp + ("margin",), "PLACEHOLDER: to be set from engine runs (solve/freeze)")
            stars = M.Stars(margin=M.PLACEHOLDER)
        elif mg is not None:
            if (not isinstance(mg, list) or len(mg) != 3 or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in mg)
                    or not (1.0 <= mg[0] < mg[1] < mg[2])):
                ctx.error(sp + ("margin",), "margin takes three increasing ratios, the first at least 1")
            else:
                stars = M.Stars(margin=tuple(float(x) for x in mg))
        if th is not None:
            stars = M.Stars(margin=stars.margin, thrift=tuple(float(x) for x in th))

    db = raw.get("debrief") or {}
    dp = path + ("debrief",)
    graded = raw.get("graded", True)
    if not isinstance(graded, bool):
        ctx.error(path + ("graded",), "expected true or false")
        graded = True
    if "predict" in raw:
        predict = _read_prediction(ctx, raw.get("predict"), path + ("predict",), answer_ids=aids)
        rs = predict.resolve
        if rs is not None and rs["kind"] == "reference_choice":
            u = next((x for x in unlocked if x.id == rs["control"]), None)
            if u is None or not u.choices or set(u.choices) != set(predict.choices or ()):
                ctx.error(path + ("predict", "resolve", "reference_choice"),
                          "reference_choice names an unlocked control whose choices are the prediction's choices")
        if rs is not None and rs["kind"] in ("best_at_step", "trend"):
            u = next((x for x in unlocked if x.id == rs["control"]), None)
            if rs["kind"] == "best_at_step" and (u is None or not u.choices or set(u.choices) != set(predict.choices or ())):
                ctx.error(path + ("predict", "resolve", "best_at_step"),
                          "best_at_step names an unlocked control whose choices are the prediction's choices")
            elif rs["kind"] == "best_at_step" and rs["step"] not in {s.label for s in steps}:
                ctx.error(path + ("predict", "resolve", "best_at_step"), f"step '{rs['step']}' is not one of this puzzle's steps")
            elif rs["kind"] == "trend" and (u is None or u.min is None or u.max is None):
                ctx.error(path + ("predict", "resolve", "trend"), "trend names an unlocked control with min and max")
        if rs is not None and rs["kind"] == "swapc_scale":
            u = next((x for x in unlocked if x.id == rs["control"]), None)
            if u is None or u.key is None or u.min is None or u.max is None or not (u.min <= rs["at"] and rs["at"] * rs["factor"] <= u.max):
                ctx.error(path + ("predict", "resolve", "swapc_scale"),
                          "swapc_scale names an unlocked numeric control, and at and at x factor lie inside its limits")
        if rs is not None and rs["kind"] == "compare_answer":
            sect, _, name = rs["than"].partition(".")
            try:
                cfgv = getattr(getattr(page_config(page, base), sect), name)
            except (AttributeError, ValueError, TypeError, KeyError):
                cfgv = None
            if isinstance(cfgv, bool) or not isinstance(cfgv, (int, float)):
                ctx.error(path + ("predict", "resolve", "compare_answer", "than"), f"'{rs['than']}' is not a number in this puzzle's {page} config")
    else:
        if graded:
            ctx.error(path, "missing key 'predict' (a graded puzzle asks for a prediction first)")
        predict = M.Prediction("choice", M.Text(""))
    debrief = M.Debrief()
    if _mapping(ctx, db, dp, set(), {"explain", "misconceptions"}) is not None:
        explain = _str_list(ctx, db, "explain", dp)
        if explain and page == "irst":
            ctx.error(dp + ("explain",), "the IRST page has no explainers in explain.py yet (PLAN.md W8)")
        else:
            from ..explain import EXPLAINERS
            for j, k in enumerate(explain):
                if k not in EXPLAINERS:
                    ctx.error(dp + ("explain", j), f"'{k}' is not an explain.py key ({sorted(EXPLAINERS)})")
        mis = []
        for j, m in enumerate(db.get("misconceptions") or []):
            mp = dp + ("misconceptions", j)
            if _mapping(ctx, m, mp, {"id", "text"}, {"when"}) is None:
                continue
            when = m.get("when")
            if when is not None and predict.choices is not None and when not in predict.choices:
                ctx.error(mp + ("when",), f"'{when}' is not a prediction choice ({list(predict.choices)})")
            mis.append(M.Misconception(id=_str(ctx, m, "id", mp), text=_text(ctx, m.get("text"), mp + ("text",)), when=when))
        debrief = M.Debrief(explain=explain, misconceptions=tuple(mis))

    teaches = _str_list(ctx, raw, "teaches", path)
    if not teaches:
        ctx.error(path + ("teaches",), "a puzzle names at least one concept it teaches")
    needs = _str_list(ctx, raw, "needs", path)
    support = _read_support(ctx, raw.get("support"), path + ("support",), needs)
    hints = _read_hints(ctx, raw.get("hints"), path + ("hints",), needs, ptype)
    method = _read_method(ctx, raw.get("method"), path + ("method",), page)

    locks = _str_list(ctx, raw, "locks", path)
    uids = {u.id for u in unlocked}
    for j, k in enumerate(locks):
        if k not in uids:
            ctx.error(path + ("locks", j), f"'{k}' is locked but not unlocked in this puzzle")

    tr = raw.get("test") or {}
    tp = path + ("test",)
    test = M.FairnessTest()
    if _mapping(ctx, tr, tp, set(), {"reference_solution", "must_fail"}) is not None:
        def cand(c, cp):
            if not isinstance(c, dict) or not c:
                ctx.error(cp, "expected a design: a mapping of unlocked key or preset to a value")
                return {}
            out = {}
            for k, v in c.items():
                if v == M.PLACEHOLDER_TOKEN:
                    ctx.warn(cp + (k,), "PLACEHOLDER: to be set from engine runs (solve/freeze)")
                    v = M.PLACEHOLDER
                out[k] = v
            return out
        ref = cand(tr["reference_solution"], tp + ("reference_solution",)) if "reference_solution" in tr else None
        mf = tuple(cand(c, tp + ("must_fail", j)) for j, c in enumerate(tr.get("must_fail") or []))
        test = M.FairnessTest(reference_solution=ref, must_fail=mf)

    p = M.Puzzle(id=pid, chapter=chapter_no, type=ptype, page=page, title=_str(ctx, raw, "title", path), mentor=mentor,
                 brief=_text(ctx, raw.get("brief"), path + ("brief",)), uses=uses, base=base, unlocked=unlocked, steps=steps,
                 predict=predict, answer=tuple(answers), requirement=tuple(reqs), stars=stars, debrief=debrief, locks=locks,
                 depends_on=_str_list(ctx, raw, "depends_on", path), reopened_by=_str_list(ctx, raw, "reopened_by", path),
                 hints=hints, test=test, source=ctx.where(path), story=_text(ctx, raw.get("story"), path + ("story",)),
                 teaches=teaches, needs=needs, support=support, method=method, graded=graded,
                 solve=_read_solve(ctx, raw.get("solve"), path + ("solve",), ptype, unlocked, reqs),
                 handoff=_read_handoff(ctx, raw.get("handoff"), path + ("handoff",)))

    # rules by type
    if not graded:
        if ptype != "estimate":
            ctx.error(path + ("graded",), "only an estimate can be an ungraded guided step")
        if reqs or locks or raw.get("stars"):
            ctx.error(path + ("graded",), "an ungraded step has no requirement, locks or stars")
    if ptype == "estimate":
        if unlocked:
            ctx.error(path + ("unlocked",), "an estimate puzzle unlocks no controls (the slate only)")
        if not answers:
            ctx.error(path, "an estimate puzzle needs an answer block")
        if method is None:
            ctx.error(path + ("method",), "an estimate gives the player a method (a slice table or a plot to read), principle 4")
    elif ptype in ("choose", "optimize", "trade", "proving") and not reqs:
        ctx.error(path, f"a {ptype} puzzle needs a requirement")
    elif ptype == "window" and not (reqs or answers):
        ctx.error(path, "a window puzzle needs a requirement or an answer block")
    if ptype == "choose" and (len(unlocked) != 1 or unlocked[0].choices is None):
        ctx.error(path + ("unlocked",), "a choose puzzle unlocks exactly one control with choices")
    if ptype == "optimize" and not any(u.key and u.choices is None for u in unlocked):
        ctx.error(path + ("unlocked",), "an optimize puzzle unlocks at least one numeric control")
    if (reqs or any(M.METRICS[a.metric]["scope"] != "pure" for a in answers)) and not steps:
        ctx.error(path, "a puzzle judged by the engine needs at least one step")
    if unlocked and reqs:          # answer-only puzzles grade the answer; their controls are for exploring
        if test.reference_solution is None:
            ctx.error(tp, "a puzzle with unlocked controls and a requirement needs test.reference_solution")
        if not test.must_fail:
            ctx.error(tp, "a puzzle with unlocked controls and a requirement needs at least one test.must_fail design")
    elif (test.reference_solution is not None or test.must_fail) and not reqs:
        ctx.error(tp, "fairness designs need a requirement to be judged against")
    for where, c in ([("reference_solution", test.reference_solution)] if test.reference_solution else []) + \
                    [(f"must_fail[{j}]", c) for j, c in enumerate(test.must_fail)]:
        for prob in candidate_problems(p, c):
            ctx.error(tp, f"{where}: {prob} (fairness designs must be legal moves, PLAN.md W4)")
        if not candidate_problems(p, c) and not any(M.is_placeholder(v) for v in c.values()):
            try:
                page_config(page, merge(base, candidate_overrides(p, c)))
            except (ValueError, TypeError, KeyError) as e:
                ctx.error(tp, f"{where} is not a valid {page} configuration: {e}")
    return p


def _read_handoff(ctx, raw, path) -> M.Handoff | None:
    """The mentor's closing word after a step (the Prologue's handoff to Chapter 1). Story only, so it states no
    numbers; where it may appear is checked with the chapter."""
    if raw is None or _mapping(ctx, raw, path, {"title", "story"}, set()) is None:
        return None
    story = _text(ctx, raw.get("story"), path + ("story",))
    if any(c.isdigit() for c in story.text):
        ctx.error(path + ("story",), "a handoff states no numbers (no invented numbers)")
    return M.Handoff(title=_str(ctx, raw, "title", path), story=story)


# ----------------------------------------------------------------------------- chapters and requests
def _read_chapter(ctx, lib, rel, mentors, quest: bool = False) -> tuple[M.Chapter | None, list[M.Puzzle], list[M.Lesson]]:
    data = ctx.read(rel)
    if data is None or _mapping(ctx, data, (), {"chapter", "puzzles"}, {"lessons", "outro"}) is None:
        return None, [], []
    ch = data["chapter"]
    if _mapping(ctx, ch, ("chapter",), {"id", "number", "title", "beat"} | ({"after"} if quest else set()),
                {"plots", "prologue", "learning", "economy"}) is None:
        return None, [], []
    prologue = ch.get("prologue", False)
    if not isinstance(prologue, bool):
        ctx.error(("chapter", "prologue"), "expected true or false")
        prologue = False
    learning = ch.get("learning", False)
    if not isinstance(learning, bool):
        ctx.error(("chapter", "learning"), "expected true or false")
        learning = False
    economy = ch.get("economy", False)
    if not isinstance(economy, bool) or (economy and (prologue or learning)):
        ctx.error(("chapter", "economy"), "expected true or false (not in the Prologue or a learning chapter)")
        economy = False
    number = ch.get("number")
    if not isinstance(number, int) or isinstance(number, bool) or number < 0 or (number == 0) != prologue:
        ctx.error(("chapter", "number"), "expected a positive integer (0 for the Prologue, and only for it)")
        number = -1
    elif quest != (number >= M.SIDE_QUEST_FIRST):
        ctx.error(("chapter", "number"), f"side quests, and only they, are numbered from {M.SIDE_QUEST_FIRST}")
    after = _str(ctx, ch, "after", ("chapter",)) if quest else None
    plots = ch.get("plots") or {}
    if not isinstance(plots, dict) or not set(plots) <= set(M.PAGES):
        ctx.error(("chapter", "plots"), f"expected plot ids per page ({', '.join(M.PAGES)})")
        plots = {}
    for page, ids in plots.items():
        for j, pid in enumerate(ids or []):
            if pid not in M.PLOT_IDS[page]:
                ctx.error(("chapter", "plots", page, j), f"'{pid}' is not a {page} plot ({list(M.PLOT_IDS[page])})")
    puzzles = []
    if not isinstance(data["puzzles"], list) or not data["puzzles"]:
        ctx.error(("puzzles",), "expected a non-empty list of puzzles")
    else:
        for i, raw in enumerate(data["puzzles"]):
            p = _read_puzzle(ctx, lib, raw, ("puzzles", i), number, mentors)
            if p is not None:
                puzzles.append(replace(p, quest=ch.get("id")) if quest else p)
    provings = [p for p in puzzles if p.type == "proving"]
    if prologue:
        if provings:
            ctx.error(("puzzles",), "the Prologue has no Proving (PLAN.md W26)")
        for i, p in enumerate(puzzles):
            if p.graded:
                ctx.error(("puzzles", i, "graded"), "every Prologue step is ungraded (graded: false)")
        handoffs = [i for i, p in enumerate(puzzles) if p.handoff is not None]
        if handoffs != [len(puzzles) - 1]:
            ctx.error(("puzzles",), "the Prologue's last step, and only it, carries the handoff to Chapter 1")
    else:
        if len(provings) != 1 or (puzzles and puzzles[-1].type != "proving"):
            ctx.error(("puzzles",), "a chapter has exactly one Proving, and it comes last")
        for i, p in enumerate(puzzles):
            if not p.graded:
                ctx.error(("puzzles", i, "graded"), "only Prologue steps are ungraded")
            if p.handoff is not None:
                ctx.error(("puzzles", i, "handoff"), "only the Prologue's last step has a handoff")
    lessons = []
    if data.get("lessons") is not None and not isinstance(data["lessons"], list):
        ctx.error(("lessons",), "expected a list of lessons")
    for i, raw in enumerate(data.get("lessons") or []):
        ls = _read_lesson(ctx, raw, ("lessons", i), number, mentors)
        if ls is None:
            continue
        if ls.before not in {p.id for p in puzzles}:
            ctx.error(("lessons", i, "before"), f"'{ls.before}' is not a puzzle of this chapter")
        lessons.append(ls)
    sequence = []
    for p in puzzles:
        sequence += [("lesson", ls.id) for ls in lessons if ls.before == p.id]
        sequence.append(("puzzle", p.id))
    chapter = M.Chapter(id=_str(ctx, ch, "id", ("chapter",)), number=number, title=_str(ctx, ch, "title", ("chapter",)),
                        beat=_text(ctx, ch.get("beat"), ("chapter", "beat")), puzzles=tuple(p.id for p in puzzles),
                        proving=provings[0].id if provings else "", plots={k: tuple(v or ()) for k, v in plots.items()},
                        source=rel, prologue=prologue, learning=learning, lessons=tuple(ls.id for ls in lessons), sequence=tuple(sequence),
                        economy=economy, outro=_read_outro(ctx, data.get("outro"), mentors, prologue),
                        quest_after=after)
    if economy:
        _check_carry(ctx, puzzles)
    else:
        for i, p in enumerate(puzzles):
            if p.stars.thrift is not None:
                ctx.error(("puzzles", i, "stars", "thrift"), "thrift stars need the SWaP-C economy (economy: true)")
    return chapter, puzzles, lessons


def _mentor(ctx, m, path, mentors) -> str:
    if m not in mentors:
        ctx.error(path, f"unknown mentor '{m}'")
    return m


def _plain_story(ctx, v, path) -> M.Text:
    t = _text(ctx, v, path)
    if any(c.isdigit() for c in t.text):
        ctx.error(path, "an outro states no numbers (no invented numbers; the summary shows the player's own)"
                  if path[0] == "outro" else "a story chapter states no numbers (nothing in it comes from the simulator)")
    return t


def _read_voices(ctx, raw, path, mentors) -> tuple[M.OutroVoice, ...]:
    """The line each mentor adds under a scene."""
    vs = raw.get("voices") or []
    if not isinstance(vs, list):
        ctx.error(path + ("voices",), "expected a list of {mentor, text}")
        return ()
    out = []
    for i, v in enumerate(vs):
        vp = path + ("voices", i)
        if _mapping(ctx, v, vp, {"mentor", "text"}, set()) is not None:
            out.append(M.OutroVoice(mentor=_mentor(ctx, v.get("mentor"), vp + ("mentor",), mentors),
                                    text=_plain_story(ctx, v.get("text"), vp + ("text",))))
    return tuple(out)


def _read_outro(ctx, raw, mentors, prologue) -> M.Outro | None:
    """The chapter's closing scene. Story only, so it states no numbers: what the player's work did is told in words,
    and any number belongs on the chapter-end summary, where it comes from the ledger."""
    if raw is None:
        return None
    path = ("outro",)
    if prologue:
        ctx.error(path, "the Prologue has no outro (it has no chapter end)")
        return None
    if _mapping(ctx, raw, path, {"title", "mentor", "story"}, {"voices"}) is None:
        return None

    voices = _read_voices(ctx, raw, path, mentors)
    return M.Outro(title=_str(ctx, raw, "title", path), mentor=_mentor(ctx, raw.get("mentor"), path + ("mentor",), mentors),
                   story=_plain_story(ctx, raw.get("story"), path + ("story",)), voices=voices)


def _read_story_chapter(ctx, rel, mentors) -> M.StoryChapter | None:
    """A chapter told as story only (Chapters 5 to 7): scenes, with no puzzle, lesson, Proving or number."""
    data = ctx.read(rel)
    if data is None or _mapping(ctx, data, (), {"chapter", "scenes"}, set()) is None:
        return None
    ch = _mapping(ctx, data.get("chapter"), ("chapter",), {"id", "number", "title", "beat"}, set())
    if ch is None:
        return None
    if isinstance(ch.get("number"), bool) or not isinstance(ch.get("number"), int):
        ctx.error(("chapter", "number"), "expected a whole number")
        return None
    raw = data.get("scenes")
    if not isinstance(raw, list) or not raw:
        ctx.error(("scenes",), "a story chapter needs at least one scene")
        return None
    scenes = []
    for i, x in enumerate(raw):
        p = ("scenes", i)
        if _mapping(ctx, x, p, {"title", "mentor", "place", "story"}, {"voices"}) is None:
            continue
        scenes.append(M.StoryScene(title=_str(ctx, x, "title", p), mentor=_mentor(ctx, x.get("mentor"), p + ("mentor",), mentors),
                                   place=_str(ctx, x, "place", p), story=_plain_story(ctx, x.get("story"), p + ("story",)),
                                   voices=_read_voices(ctx, x, p, mentors)))
    return M.StoryChapter(id=_str(ctx, ch, "id", ("chapter",)), number=ch["number"], title=_str(ctx, ch, "title", ("chapter",)),
                          beat=_plain_story(ctx, ch.get("beat"), ("chapter", "beat")), scenes=tuple(scenes),
                          source=ctx.where(("chapter",)))


def _check_carry(ctx, puzzles) -> None:
    """In an economy chapter every puzzle the engine judges flies one drake, and economy.yaml gives its carry limit."""
    from .economy import EconomyError, load as load_economy
    try:
        eco = load_economy(str(ctx.data_dir))
    except (OSError, EconomyError) as e:
        ctx.error(("chapter", "economy"), f"economy.yaml: {e}")
        return
    for i, p in enumerate(puzzles):
        if not p.steps:
            continue
        drakes = [u.split(":", 1)[1] for u in p.uses if u.startswith("breed:")]
        mounts = [u.split(":", 1)[1] for u in p.uses if u.startswith("mount:")]
        if len(drakes) != 1 or len(mounts) > 1:
            ctx.error(("puzzles", i, "use"), "a puzzle in an economy chapter flies exactly one breed (its carry limit "
                      "applies), or names the one drake that carries the glass with mount:<id>")
        elif (mounts or drakes)[0] not in eco.carry_limit_kg:
            ctx.error(("puzzles", i, "use"), f"economy.yaml has no carry limit for '{(mounts or drakes)[0]}'")
    for i, p in enumerate(puzzles):
        if p.stars.thrift is not None and (not p.steps or p.chapter not in eco.budgets):
            ctx.error(("puzzles", i, "stars", "thrift"), "thrift stars need a design that flies and a budget for the chapter in economy.yaml")


def _check_teaching(ctx_issues: list, campaign_parts: dict) -> None:
    """Teach before testing (principles 1, 2, 6): walk everything in play order; a concept must be introduced by a
    lesson before a puzzle practises it, and an equation's concept before a puzzle needs it; every support kind a
    puzzle claims must exist on the equation; a hint's worked example must exist."""
    concepts, equations = campaign_parts["concepts"], campaign_parts["equations"]
    lessons, puzzles, sequence = campaign_parts["lessons"], campaign_parts["puzzles"], campaign_parts["sequence"]

    def err(src, path, msg):
        file, line = (src.rsplit(":", 1) + [None])[:2]
        ctx_issues.append(Issue("error", file, int(line) if line and line.isdigit() else None, path, msg))

    # a side quest builds on the main campaign up to the Proving that opens it, and on nothing later
    introduced: set[str] = {c for lid in campaign_parts.get("already", ()) for c in lessons[lid].teaches}
    for kind, xid in sequence:
        if kind == "lesson":
            ls = lessons[xid]
            for c in ls.teaches + ls.builds_on:
                if c not in concepts:
                    err(ls.source, f"{xid}.teaches", f"unknown concept '{c}'")
            for c in ls.builds_on:
                if c in concepts and c not in introduced:
                    err(ls.source, f"{xid}.builds_on", f"'{c}' is not introduced before this lesson")
            for sec in ls.sections:
                if sec.kind in ("equation", "derivation"):
                    eq = equations.get(sec.ref)
                    if eq is None:
                        err(ls.source, f"{xid}.sections", f"unknown equation '{sec.ref}'")
                    elif sec.kind == "derivation" and not eq.derivation:
                        err(ls.source, f"{xid}.sections", f"equation '{sec.ref}' has no derivation")
                    elif eq.concept not in introduced | set(ls.teaches):
                        err(ls.source, f"{xid}.sections", f"equation '{sec.ref}' belongs to '{eq.concept}', not introduced yet")
            introduced |= set(ls.teaches)
            continue
        p = puzzles[xid]
        for c in p.teaches:
            if c not in concepts:
                err(p.source, f"{xid}.teaches", f"unknown concept '{c}'")
            elif c not in introduced:
                err(p.source, f"{xid}.teaches", f"'{c}' is tested before any lesson introduces it (principles 1 and 6)")
        for e in p.needs:
            eq = equations.get(e)
            if eq is None:
                err(p.source, f"{xid}.needs", f"unknown equation '{e}'")
                continue
            if eq.concept not in introduced:
                err(p.source, f"{xid}.needs", f"'{e}' belongs to '{eq.concept}', which no earlier lesson introduces")
            for k in p.support.get(e, ()):
                if k not in eq.supports():
                    err(p.source, f"{xid}.support.{e}", f"equation '{e}' has no {k}")
        we = p.hints.worked_example
        if we in equations and equations[we].worked_example is None:
            err(p.source, f"{xid}.hints.worked_example", f"equation '{we}' has no worked example")


def _read_requests(ctx, lib, rel, puzzles: dict, mentors, chapters=()) -> dict:
    data = ctx.read(rel)
    out: dict = {}
    if data is None:
        return out
    if not isinstance(data, dict) or set(data) != {"requests"}:
        ctx.error((), "expected a single top-level key 'requests'")
        return out
    order = list(puzzles)
    for i, r in enumerate(data["requests"] or []):
        path = ("requests", i)
        if _mapping(ctx, r, path, {"id", "title", "on_lock", "reopens", "mentors", "text", "pass_text"}, {"add_steps", "patrol_h"}) is None:
            continue
        rid = _str(ctx, r, "id", path)
        on_lock = r.get("on_lock")
        if on_lock not in puzzles:
            ctx.error(path + ("on_lock",), f"unknown puzzle '{on_lock}'")
        elif puzzles[on_lock].quest:
            ctx.error(path + ("on_lock",), f"'{on_lock}' is in a side quest, which fires no change request")
        adds = []
        for j, a in enumerate(r.get("add_steps") or []):
            ap = path + ("add_steps", j)
            if _mapping(ctx, a, ap, {"proving", "steps"}, set()) is None:
                continue
            target = puzzles.get(a.get("proving"))
            if target is None or not target.is_proving:
                ctx.error(ap + ("proving",), f"'{a.get('proving')}' is not a Proving")
                continue
            steps = _read_steps(ctx, lib, target.page, a.get("steps"), ap + ("steps",))
            clash = {s.label for s in steps} & {s.label for s in target.steps}
            if clash:
                ctx.error(ap + ("steps",), f"step labels already used by {target.id}: {sorted(clash)}")
            adds.append(M.AddSteps(proving=target.id, steps=steps))
        reopens = _str_list(ctx, r, "reopens", path)
        # the game doc's rule is "never more than two decisions at once": requests.build reopens at most MAX_REOPENS,
        # chosen from this list by what moves the failing Proving, so a request that touches two Provings may list the
        # decisions of both (cr-night-raids, PLAN.md W67)
        if not 1 <= len(reopens) <= 2 * max(1, len(adds)):
            ctx.error(path + ("reopens",), "a change request names one or two decisions for each Proving it adds steps to")
        for j, pid in enumerate(reopens):
            p = puzzles.get(pid)
            if p is None:
                ctx.error(path + ("reopens", j), f"unknown puzzle '{pid}'")
                continue
            if p.quest:
                ctx.error(path + ("reopens", j), f"'{pid}' is in a side quest, whose decisions are never reopened")
            if not p.locks:
                ctx.error(path + ("reopens", j), f"'{pid}' locks no decision, so it cannot be reopened")
            if on_lock in puzzles and order.index(pid) > order.index(on_lock):
                ctx.error(path + ("reopens", j), f"'{pid}' is played after '{on_lock}', so it is not locked when the request fires")
            if rid not in p.reopened_by:
                ctx.error(path + ("reopens", j), f"'{pid}' does not list '{rid}' in reopened_by")
        ms = _str_list(ctx, r, "mentors", path)
        for j, m in enumerate(ms):
            if m not in mentors:
                ctx.error(path + ("mentors", j), f"unknown mentor '{m}'")
        patrol = r.get("patrol_h")
        if patrol is not None:
            # a game rule (economy.price): the boiler's fuel for this patrol is weighed in every carry check from now on
            if isinstance(patrol, bool) or not isinstance(patrol, (int, float)) or not 0 < patrol <= 24:
                ctx.error(path + ("patrol_h",), "patrol_h: hours of patrol, more than 0 and at most 24")
                patrol = None
            elif on_lock in puzzles and not any(c.economy and c.number == puzzles[on_lock].chapter for c in chapters):
                ctx.error(path + ("patrol_h",), "patrol_h weighs fuel, so it needs a request fired in a chapter with economy: true")
        if rid in out:
            ctx.error(path + ("id",), f"duplicate request id '{rid}'")
        out[rid] = M.ChangeRequest(id=rid, title=_str(ctx, r, "title", path), on_lock=on_lock, add_steps=tuple(adds),
                                   reopens=reopens, mentors=ms, text=_text(ctx, r.get("text"), path + ("text",)),
                                   pass_text=_text(ctx, r.get("pass_text"), path + ("pass_text",)), source=ctx.where(path),
                                   patrol_h=None if patrol is None else float(patrol))
    return out


def content_hash(data_dir: Path = DATA_DIR) -> str:
    """SHA-256 over every content file (relative path and bytes), in path order."""
    h = hashlib.sha256()
    for p in sorted(x for x in data_dir.rglob("*") if x.is_file() and x.suffix in (".yaml", ".md")):
        h.update(p.relative_to(data_dir).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


# ----------------------------------------------------------------------------- entry points
def check(data_dir: str | Path | None = None) -> tuple[M.Campaign | None, list[Issue]]:
    """Load and validate everything; returns the campaign (None if the top file is unusable) and every issue."""
    data_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    ctx = _Ctx(data_dir)
    top = ctx.read(CAMPAIGN_FILE)
    if top is None or _mapping(ctx, top, (), {"id", "version", "title", "chapters", "requests", "lexicon", "breeds",
                                               "regions", "mentors", "concepts", "equations"}, {"settings", "side_quests", "story_chapters"}) is None:
        return None, ctx.issues
    mentors = {}
    for i, m in enumerate(top.get("mentors") or []):
        if _mapping(ctx, m, ("mentors", i), {"id", "name", "role"}, set()) is not None:
            if m["id"] in mentors:
                ctx.error(("mentors", i, "id"), f"duplicate mentor '{m['id']}'")
            mentors[m["id"]] = M.Mentor(id=m["id"], name=m["name"], role=m["role"])
    chapter_files = [(rel, False) for rel in top.get("chapters") or []] + [(rel, True) for rel in top.get("side_quests") or []]
    ident = dict(id=_str(ctx, top, "id", ()), version=str(top.get("version")), title=_str(ctx, top, "title", ()))
    libs = {k: top.get(k) for k in ("requests", "lexicon", "breeds", "regions", "concepts", "equations", "settings")}

    lib = dict(breed=_read_library(ctx, libs["breeds"], "breeds", M.Breed),
               region=_read_library(ctx, libs["regions"], "regions", M.Region),
               setting=_read_library(ctx, libs["settings"], "settings", M.Setting) if libs["settings"] else {})
    lexicon = _read_lexicon(ctx, libs["lexicon"])
    concepts = _read_concepts(ctx, libs["concepts"])
    equations = _read_equations(ctx, libs["equations"], concepts)
    chapters, quests, puzzles, lessons = [], [], {}, {}
    for rel, is_quest in chapter_files:
        ch, ps, ls = _read_chapter(ctx, lib, rel, mentors, is_quest)
        if ch is None:
            continue
        (quests if is_quest else chapters).append(ch)
        for p in ps:
            if p.id in puzzles or p.id in lessons:
                ctx.issues.append(Issue("error", rel, None, p.id, "duplicate puzzle id (ids are shared with lessons)"))
            puzzles[p.id] = p
        for x in ls:
            if x.id in puzzles or x.id in lessons:
                ctx.issues.append(Issue("error", rel, None, x.id, "duplicate lesson id (ids are shared with puzzles)"))
            lessons[x.id] = x
    nums = [c.number for c in chapters]
    first = 0 if chapters and chapters[0].prologue else 1
    if nums != list(range(first, first + len(nums))):
        ctx.issues.append(Issue("error", CAMPAIGN_FILE, None, "chapters",
                                f"chapters must be numbered 1, 2, ... in order, after an optional Prologue 0 (got {nums})"))
    stories = [x for x in (_read_story_chapter(ctx, rel, mentors) for rel in top.get("story_chapters") or []) if x is not None]
    last = nums[-1] if nums else 0
    if [x.number for x in stories] != list(range(last + 1, last + 1 + len(stories))):
        ctx.issues.append(Issue("error", CAMPAIGN_FILE, None, "story_chapters",
                                f"story chapters carry on from Chapter {last} in order (got {[x.number for x in stories]})"))
    if {x.id for x in stories} & {c.id for c in chapters + quests} or len({x.id for x in stories}) != len(stories):
        ctx.issues.append(Issue("error", CAMPAIGN_FILE, None, "story_chapters", "a story chapter shares its id with another chapter"))
    parts = dict(concepts=concepts, equations=equations, lessons=lessons, puzzles=puzzles)
    _check_teaching(ctx.issues, dict(parts, sequence=[it for ch in chapters for it in ch.sequence]))
    if len({q.number for q in quests}) != len(quests):
        ctx.issues.append(Issue("error", CAMPAIGN_FILE, None, "side_quests", "two side quests share a number"))
    for q in quests:
        opener = next((ch for ch in chapters if ch.proving and ch.proving == q.quest_after), None)
        if opener is None:
            ctx.issues.append(Issue("error", q.source, None, "chapter.after", f"'{q.quest_after}' is not a main chapter's Proving"))
            continue
        _check_teaching(ctx.issues, dict(parts, sequence=q.sequence,
                                         already=[lid for ch in chapters if ch.number <= opener.number for lid in ch.lessons]))
    requests = _read_requests(ctx, lib, libs["requests"], puzzles, mentors, chapters)

    # cross references that need every puzzle
    order = list(puzzles)
    for p in puzzles.values():
        file, line = (p.source.rsplit(":", 1) + [None])[:2]
        for d in p.depends_on:
            if d not in puzzles:
                ctx.issues.append(Issue("error", file, int(line) if line else None, f"{p.id}.depends_on", f"unknown puzzle '{d}'"))
            elif puzzles[d].quest != p.quest:
                ctx.issues.append(Issue("error", file, int(line) if line else None, f"{p.id}.depends_on",
                                        f"'{d}' is not in the same run as '{p.id}' (a side quest's instrument is its own)"))
            elif order.index(d) >= order.index(p.id):
                ctx.issues.append(Issue("error", file, int(line) if line else None, f"{p.id}.depends_on", f"'{d}' is not played before '{p.id}'"))
        for r in p.reopened_by:
            if r not in requests:
                ctx.issues.append(Issue("error", file, int(line) if line else None, f"{p.id}.reopened_by", f"unknown change request '{r}'"))
            elif p.id not in requests[r].reopens:
                ctx.issues.append(Issue("error", file, int(line) if line else None, f"{p.id}.reopened_by", f"'{r}' does not reopen '{p.id}'"))

    campaign = M.Campaign(**ident, chapters=tuple(chapters), puzzles=puzzles, requests=requests, mentors=mentors,
                          breeds=lib["breed"], regions=lib["region"], lexicon=lexicon, content_hash=content_hash(data_dir),
                          concepts=concepts, equations=equations, lessons=lessons, settings=lib["setting"], side_quests=tuple(quests),
                          story_chapters=tuple(stories))
    return campaign, ctx.issues


def load_campaign(data_dir: str | Path | None = None) -> M.Campaign:
    """The validated campaign; raises :class:`ContentError` listing every error (warnings are allowed)."""
    campaign, issues = check(data_dir)
    if campaign is None or any(i.level == "error" for i in issues):
        raise ContentError(issues)
    return campaign
