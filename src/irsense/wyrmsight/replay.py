"""Replay a save: the current design per page, progress, and the regrade report when the engine changed (technical doc,
"Persistence and versioning").

Regrade rules:

1. Every active entry is judged again against the ledger as it stood when it was locked, with the steps fired change
   requests add and the slate answers the entry keeps (task 9). An estimate puzzle locked before entries kept their
   answers cannot be re-judged (PLAN.md W39); the report lists it as skipped.
2. A pass never becomes a fail silently: when a past puzzle now fails, the save is flagged and that chapter's Proving
   is re-run; if it fails, the report carries a design-driven change request for it ("the guild's measurements have
   improved") and the save keeps it pending. A side quest is only reported: nothing later rests on it.
3. Stars may go up or down; the report shows both values.

The regrade runs when the save's engine provenance (model version, schema version, data-file hashes) differs from the
running engine, or when ``force`` is set.
"""
from __future__ import annotations

from . import model as M
from . import requests as R
from .judge import JudgeError, judge
from .ledger import Ledger, engine_provenance

IMPROVED = "The guild's measurements have improved: an earlier decision no longer meets its requirement."


def progress(campaign: M.Campaign, ledger: Ledger) -> dict:
    order = campaign.puzzle_order()
    locked = [pid for pid in order if ledger.active_entry(pid) is not None]
    chapters = [dict(id=ch.id, number=ch.number, done=ledger.active_entry(ch.proving) is not None)
                for ch in campaign.chapters if not ch.prologue]
    quests = [dict(id=ch.id, number=ch.number, open=ledger.active_entry(ch.quest_after) is not None,
                   done=ledger.active_entry(ch.proving) is not None) for ch in campaign.side_quests]
    nxt = next((pid for pid in order if ledger.active_entry(pid) is None), None)
    return dict(locked=locked, total=len(order), chapters=chapters, next=nxt, side_quests=quests)


def regrade(campaign: M.Campaign, ledger: Ledger) -> dict:
    regraded, skipped, now_failing = [], [], []
    for e in ledger.active():
        p = campaign.puzzles.get(e.puzzle)
        if p is None or not p.graded:
            skipped.append(dict(seq=e.seq, puzzle=e.puzzle, reason="no longer in the campaign"))
            continue
        if p.answer and not e.answers:
            skipped.append(dict(seq=e.seq, puzzle=e.puzzle, reason="graded on slate answers this save does not keep"))
            continue
        then = Ledger(tuple(x for x in ledger.entries if x.seq < e.seq))
        pred = R.stored_prediction(p, e)        # the stored prediction (a save always has one; a bare ledger may not)
        try:
            v = judge(campaign, then, e.puzzle, candidate=e.design, prediction=pred, hints_used=e.hints_used,
                      answers=e.answers or {}, extra_steps=R.added_steps(campaign, ledger, e.puzzle))
        except JudgeError as ex:
            skipped.append(dict(seq=e.seq, puzzle=e.puzzle, reason=str(ex)))
            continue
        before = e.result or {}
        after = dict(passed=v["passed"], margin=v["margin"], stars=v["stars"])
        changed = before.get("passed") != after["passed"] or before.get("stars") != after["stars"]
        regraded.append(dict(seq=e.seq, puzzle=e.puzzle, before=before, after=after, changed=changed))
        if before.get("passed") and not after["passed"]:
            now_failing.append(e.puzzle)
    requests = []
    for ch in campaign.chapters:
        if any(campaign.puzzles[pid].chapter == ch.number for pid in now_failing) and ledger.active_entry(ch.proving):
            c = R.check(campaign, ledger, ch.proving)
            if not c.passed:
                r = R.build(campaign, ledger, ch.proving, c, None)
                r["text"] = IMPROVED
                requests.append(r)
    return dict(regraded=regraded, skipped=skipped, flagged=bool(now_failing), now_failing=now_failing,
                requests=requests)


def replay(campaign: M.Campaign, save: M.SaveGame, *, force: bool = False) -> dict:
    """Configs per page, progress, and (when the engine changed, or ``force``) the regrade report and updated save."""
    from dataclasses import replace
    ledger = Ledger(save.ledger)
    current = engine_provenance()
    changed = {k: dict(save=save.engine.get(k), now=current[k]) for k in current if save.engine.get(k) != current[k]}
    out = dict(configs={page: ledger.config(page).to_dict() for page in M.PAGES}, progress=progress(campaign, ledger),
               engine=dict(changed=bool(changed), differences=sorted(changed)), regrade=None, save=save)
    content_changed = save.campaign.get("content_hash") != campaign.content_hash
    out["content"] = dict(changed=content_changed)
    if changed or force:
        rep = regrade(campaign, ledger)
        out["regrade"] = rep
        pend = list(save.pending_requests) + [p for p in R.pending(rep["requests"])
                                              if p["id"] not in {q.get("id") for q in save.pending_requests}]
        position = save.position
        if len(pend) > len(save.pending_requests):
            # a lost Proving reopens decisions: the player goes there next (the chapter's change request)
            q = pend[len(save.pending_requests)]
            first = (q["reopens"] or list((q.get("offer_reference") or {}).get("designs") or {}) or [None])[0]
            if first is not None:
                position = dict(chapter=campaign.puzzles[first].chapter, puzzle=first, state="change_request")
        out["save"] = replace(save, engine=current, pending_requests=tuple(pend), position=position)
    return out
