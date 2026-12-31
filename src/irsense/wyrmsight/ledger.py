"""The design ledger: the player's instrument as an ordered stack of locked decisions (technical doc, "Data model").

The current design of a page is ``defaults ⊕ diffs`` of the active entries in ``seq`` order, merged with
``guided.merge``. An entry is active unless a later entry supersedes it; reopening a decision appends a superseding
entry and never edits the old one, so the ledger is an audit trail.

Each entry belongs to its puzzle's page. The shared physics sections (atmosphere, optics) of its diff are copied to
the other page as well, keeping only keys the other page offers (``SHARED_SECTIONS``). Band and detector stay per
page: the watchtower glass (imager) and the patrol glass (IRST) are two instruments, and a band preset sets the whole
detector block, so sharing either would split a preset or make Chapter 2's band choice undo Chapter 1's (PLAN.md W35).
Geometry stays per page too.

A side quest flies an instrument of its own: its entries carry the quest's id, the main design never reads them, and the
quest's puzzles read only them (PLAN.md SQ1).

Also here: entry validation, the save-game format (``wyrmsight-save/1``) with a migration hook, and the share link
(the active decisions, deflate-compressed, base64url).
"""
from __future__ import annotations

import base64
import copy
import json
import re
import zlib
from dataclasses import asdict, dataclass, replace

from .. import __version__
from ..cache import stable_hash
from ..config import SCHEMA_VERSION
from ..guided import merge
from . import model as M
from .loader import candidate_overrides, page_config, page_controls

SHARED_SECTIONS = ("atmosphere", "optics")      # PLAN.md W35: band and detector stay per page
SAVE_FORMAT = "wyrmsight-save"
SAVE_VERSION = 1
SHARE_PREFIX = "w1."
SHARE_MAX_BYTES = 64 * 1024          # decompressed share-link payload
# Migrations from save version n to n + 1 (a function of the parsed JSON). None exist yet: version 1 is the first.
MIGRATIONS: dict = {}


class LedgerError(ValueError):
    pass


# ----------------------------------------------------------------------------- diffs between pages
def _flatten(d: dict, prefix: str = "") -> dict[str, object]:
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        else:
            out[key] = v
    return out


def _unflatten(flat: dict[str, object]) -> dict:
    out: dict = {}
    for dotted, v in flat.items():
        d = out
        *head, last = dotted.split(".")
        for k in head:
            d = d.setdefault(k, {})
        d[last] = copy.deepcopy(v)
    return out


def shared_part(diff: dict, to_page: str) -> dict:
    """The part of a diff that carries over to ``to_page``: shared sections, keys that page offers."""
    controls = page_controls(to_page)
    flat = _flatten({k: v for k, v in diff.items() if k in SHARED_SECTIONS})
    return _unflatten({k: v for k, v in flat.items() if k in controls})


DESIGN_PREFIX = "design:"     # a design-driven change request: "design:<proving id>" (requests.py)


def may_reopen(campaign: M.Campaign, request_id: str, puzzle_id: str) -> bool:
    """Whether ``request_id`` can reopen ``puzzle_id``: a scripted request names its decisions in ``reopens``; a
    design-driven one (``design:<proving>``) can reopen any graded decision: the one that broke the Proving may have
    been locked after it."""
    if isinstance(request_id, str) and request_id.startswith(DESIGN_PREFIX):
        proving = campaign.puzzles.get(request_id[len(DESIGN_PREFIX):])
        return proving is not None and proving.is_proving and puzzle_id in campaign.puzzle_order()
    req = campaign.requests.get(request_id)
    return req is not None and puzzle_id in req.reopens


def entry_diff(puzzle: M.Puzzle, design: dict) -> dict:
    """What a locked design persists: the overrides of the puzzle's ``locks`` only."""
    return candidate_overrides(puzzle, {k: v for k, v in design.items() if k in puzzle.locks})


# ----------------------------------------------------------------------------- the ledger
@dataclass(frozen=True)
class Ledger:
    entries: tuple[M.LedgerEntry, ...] = ()

    # --- reading
    def active(self) -> list[M.LedgerEntry]:
        """Entries not superseded, in seq order."""
        dead = {e.supersedes for e in self.entries if e.supersedes is not None}
        return [e for e in self.entries if e.seq not in dead]

    def active_entry(self, puzzle: str) -> M.LedgerEntry | None:
        return next((e for e in self.active() if e.puzzle == puzzle), None)

    def history(self, puzzle: str) -> list[M.LedgerEntry]:
        """Every entry of a puzzle, oldest first (the old versions a reopen keeps)."""
        return [e for e in self.entries if e.puzzle == puzzle]

    def overrides(self, page: str, quest: str | None = None) -> dict:
        """The page's design as overrides on its defaults (the URL-style diff): the main instrument's, or a side quest's."""
        out: dict = {}
        for e in self.active():
            if e.quest != quest:
                continue
            out = merge(out, copy.deepcopy(e.diff) if e.page == page else shared_part(e.diff, page))
        return out

    def config(self, page: str, quest: str | None = None):
        """The page's current config (validated)."""
        return page_config(page, self.overrides(page, quest))

    def configs(self) -> dict:
        return {page: self.config(page) for page in M.PAGES}

    # --- writing (each returns a new Ledger)
    def lock(self, puzzle: M.Puzzle, design: dict, *, rationale: str = "", prediction: dict | None = None,
             result: dict | None = None, hints_used: int = 0, reopened_by: str | None = None,
             campaign: M.Campaign | None = None, answers: dict | None = None) -> "Ledger":
        """Append the decision of ``puzzle``. If the puzzle already has an active entry, a reopen is required:
        pass ``reopened_by`` (the change request) and the new entry supersedes the old one."""
        old = self.active_entry(puzzle.id)
        if old is not None and reopened_by is None:
            raise LedgerError(f"{puzzle.id} is already locked (seq {old.seq}); only a change request can reopen it")
        if old is None and reopened_by is not None:
            raise LedgerError(f"{puzzle.id} has no locked decision to reopen")
        if reopened_by is not None and campaign is not None and not may_reopen(campaign, reopened_by, puzzle.id):
            raise LedgerError(f"change request {reopened_by!r} does not reopen {puzzle.id}")
        from .loader import candidate_problems
        probs = candidate_problems(puzzle, design) + [f"{k} is a placeholder" for k, v in design.items() if M.is_placeholder(v)]
        if probs:
            raise LedgerError(f"{puzzle.id}: " + "; ".join(probs))
        diff = entry_diff(puzzle, design)
        entry = M.LedgerEntry(seq=len(self.entries), puzzle=puzzle.id, page=puzzle.page, design=copy.deepcopy(design),
                              diff=diff, rationale=rationale, prediction=prediction, result=result, hints_used=hints_used,
                              supersedes=old.seq if old is not None else None, reopened_by=reopened_by,
                              answers=copy.deepcopy(answers) if answers else None, quest=puzzle.quest)
        new = Ledger(self.entries + (entry,))
        cfg = new.config(puzzle.page, puzzle.quest)          # raises if the merged design is not a valid config
        return Ledger(new.entries[:-1] + (replace(entry, provenance=entry_provenance(cfg)),))

    def validate(self, campaign: M.Campaign | None = None) -> None:
        """Raise :class:`LedgerError` on any broken invariant (see the module docstring)."""
        superseded: set[int] = set()
        for i, e in enumerate(self.entries):
            where = f"ledger entry seq {e.seq}"
            if e.seq != i:
                raise LedgerError(f"{where}: seq must be {i} (entries are numbered 0, 1, ... in order)")
            if e.page not in M.PAGES:
                raise LedgerError(f"{where}: unknown page {e.page!r}")
            if (e.supersedes is None) != (e.reopened_by is None):
                raise LedgerError(f"{where}: supersedes and reopened_by go together")
            if e.supersedes is not None:
                if not 0 <= e.supersedes < e.seq:
                    raise LedgerError(f"{where}: supersedes must name an earlier entry")
                old = self.entries[e.supersedes]
                if old.puzzle != e.puzzle:
                    raise LedgerError(f"{where}: supersedes an entry of another puzzle ({old.puzzle})")
                if e.supersedes in superseded:
                    raise LedgerError(f"{where}: entry {e.supersedes} is already superseded")
                superseded.add(e.supersedes)
            elif any(x.puzzle == e.puzzle and x.seq not in superseded for x in self.entries[:i]):
                raise LedgerError(f"{where}: {e.puzzle} is locked twice without a reopen")
            if campaign is not None:
                p = campaign.puzzles.get(e.puzzle)
                if p is None:
                    raise LedgerError(f"{where}: unknown puzzle {e.puzzle!r}")
                if p.page != e.page:
                    raise LedgerError(f"{where}: {e.puzzle} is on the {p.page} page, not {e.page}")
                if p.quest != e.quest:
                    raise LedgerError(f"{where}: {e.puzzle} belongs to {p.quest or 'the main campaign'}, not {e.quest or 'the main campaign'}")
                if e.reopened_by is not None and not may_reopen(campaign, e.reopened_by, e.puzzle):
                    raise LedgerError(f"{where}: change request {e.reopened_by!r} does not reopen {e.puzzle}")
                from .loader import candidate_problems
                probs = candidate_problems(p, e.design)
                if probs:
                    raise LedgerError(f"{where}: " + "; ".join(probs))
                if e.diff != entry_diff(p, e.design):
                    raise LedgerError(f"{where}: diff does not match the design")
        for quest in dict.fromkeys([None, *(e.quest for e in self.entries)]):
            for page in M.PAGES:
                try:
                    self.config(page, quest)
                except (ValueError, TypeError, KeyError) as ex:
                    raise LedgerError(f"the replayed {page} design is not a valid configuration: {ex}") from None


def entry_provenance(cfg) -> dict:
    """Engine version and the hash of the page config itself (PLAN.md W6: not provenance.config_hash, which hashes the
    imager Config the IRST page builds internally and so ignores IRST-only keys)."""
    return dict(model_version=__version__, schema_version=SCHEMA_VERSION, config_hash=stable_hash(cfg.to_dict()))


def engine_provenance() -> dict:
    from ..provenance import data_file_hashes
    return dict(model_version=__version__, schema_version=SCHEMA_VERSION, data_files=dict(data_file_hashes()))


# ----------------------------------------------------------------------------- save game
def new_save(campaign: M.Campaign) -> M.SaveGame:
    first = campaign.puzzle_order()[0]
    return M.SaveGame(campaign=dict(id=campaign.id, version=campaign.version, content_hash=campaign.content_hash),
                      engine=engine_provenance(), ledger=(),
                      position=dict(chapter=campaign.puzzles[first].chapter, puzzle=first, state="brief"))


def save_to_dict(save: M.SaveGame) -> dict:
    return {"format": f"{SAVE_FORMAT}/{SAVE_VERSION}", "campaign": copy.deepcopy(save.campaign),
            "engine": copy.deepcopy(save.engine), "player": copy.deepcopy(save.player),
            "position": copy.deepcopy(save.position), "pending_requests": list(save.pending_requests),
            "ledger": [asdict(e) for e in save.ledger]}


def save_to_json(save: M.SaveGame) -> str:
    return json.dumps(save_to_dict(save), sort_keys=True, ensure_ascii=False, allow_nan=False)


_ENTRY_FIELDS = set(M.LedgerEntry.__dataclass_fields__)


def save_from_dict(d: dict, campaign: M.Campaign | None = None) -> M.SaveGame:
    """Parse, migrate and validate a save. Newer formats are refused; older ones are migrated (``MIGRATIONS``)."""
    if not isinstance(d, dict):
        raise LedgerError("a save game is a JSON object")
    m = re.fullmatch(rf"{SAVE_FORMAT}/(\d+)", str(d.get("format", "")))
    if not m:
        raise LedgerError(f"not a Wyrmsight save (format {d.get('format')!r})")
    version = int(m.group(1))
    if version > SAVE_VERSION:
        raise LedgerError(f"this save is format {version}, newer than this version of irsense reads ({SAVE_VERSION}); "
                          "update irsense to load it")
    d = copy.deepcopy(d)
    while version < SAVE_VERSION:
        if version not in MIGRATIONS:
            raise LedgerError(f"no migration from save format {version}")
        d = MIGRATIONS[version](d)
        version += 1
    allowed = {"format", "campaign", "engine", "player", "position", "pending_requests", "ledger"}
    extra = set(d) - allowed
    if extra:
        raise LedgerError(f"unknown save keys: {sorted(extra)}")
    for k in ("campaign", "engine", "ledger"):
        if k not in d:
            raise LedgerError(f"save is missing '{k}'")
    entries = []
    for i, e in enumerate(d["ledger"]):
        if not isinstance(e, dict) or set(e) - _ENTRY_FIELDS or not {"seq", "puzzle", "page", "design", "diff"} <= set(e):
            raise LedgerError(f"ledger entry {i} is malformed")
        entries.append(M.LedgerEntry(**e))
    pos = d.get("position") or {}
    if not isinstance(pos, dict) or ("draft" in pos and not isinstance(pos["draft"], dict)):
        raise LedgerError("position is malformed")
    if pos.get("state") is not None and pos["state"] not in M.SAVE_STATES:
        raise LedgerError(f"unknown position state {pos['state']!r}")
    if campaign is not None and pos.get("puzzle") is not None and pos["puzzle"] not in campaign.puzzles:
        pos = dict(pos, puzzle=None)       # content changed: resume at the chapter start (technical doc)
    pend = d.get("pending_requests") or []
    for i, q in enumerate(pend):
        if not isinstance(q, dict) or not isinstance(q.get("id"), str) or not isinstance(q.get("reopens", []), list):
            raise LedgerError(f"pending request {i} is malformed")
        if campaign is not None:
            for pid in q.get("reopens", []) + list(((q.get("offer_reference") or {}).get("designs") or {})):
                if not may_reopen(campaign, q["id"], pid):
                    raise LedgerError(f"pending request {q['id']!r} cannot reopen {pid!r}")
    save = M.SaveGame(campaign=d["campaign"], engine=d["engine"], ledger=tuple(entries), player=d.get("player") or {"lens": "guild"},
                      position=pos, pending_requests=tuple(d.get("pending_requests") or ()))
    Ledger(save.ledger).validate(campaign)
    return save


def save_from_json(text: str, campaign: M.Campaign | None = None) -> M.SaveGame:
    try:
        d = json.loads(text)
    except json.JSONDecodeError as e:
        raise LedgerError(f"save file is not valid JSON: {e}") from None
    return save_from_dict(d, campaign)


# ----------------------------------------------------------------------------- share link
def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def encode_share(ledger: Ledger) -> str:
    """The active decisions as a URL-safe token: 'w1.' + base64url(raw deflate(JSON [[puzzle, design, rationale], ...])).
    Raw deflate is what the browser's built-in DecompressionStream('deflate-raw') reads, so no library is needed."""
    payload = json.dumps([[e.puzzle, e.design, e.rationale] for e in ledger.active()], sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    return SHARE_PREFIX + _b64u(co.compress(payload) + co.flush())


def decode_share(token: str, campaign: M.Campaign) -> Ledger:
    """Rebuild a ledger from a share token by locking each decision again (so every move is re-validated)."""
    if not token.startswith(SHARE_PREFIX):
        raise LedgerError("not a Wyrmsight share link")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", token[len(SHARE_PREFIX):]):
        raise LedgerError("share link could not be read (not base64url)")
    try:
        do = zlib.decompressobj(-15)
        raw = do.decompress(_unb64u(token[len(SHARE_PREFIX):]), SHARE_MAX_BYTES)
        if do.unconsumed_tail or not do.eof:
            raise LedgerError("share link is too large or truncated")
        items = json.loads(raw)
    except (ValueError, zlib.error) as e:
        if isinstance(e, LedgerError):
            raise
        raise LedgerError(f"share link could not be read ({e})") from None
    if not isinstance(items, list):
        raise LedgerError("share link could not be read (not a list)")
    led = Ledger()
    for it in items:
        if not (isinstance(it, list) and len(it) == 3 and isinstance(it[0], str) and isinstance(it[1], dict) and isinstance(it[2], str)):
            raise LedgerError("share link could not be read (malformed decision)")
        p = campaign.puzzles.get(it[0])
        if p is None:
            raise LedgerError(f"share link names an unknown puzzle {it[0]!r}")
        led = led.lock(p, it[1], rationale=it[2])
    return led
