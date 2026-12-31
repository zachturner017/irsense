"""Wyrmsight API under /api/wyrmsight (technical doc, "API endpoints").

The server keeps nothing about the player: every call that needs the design carries the save game, and the browser owns
it. Grading runs through the IRST page's compute slots (two at a time, then a short queue, then 429). The chapter
warm-up does not: it is background work, so it runs in its own lane, one at a time, and a request for a chapter whose
warm-up is already running or waiting joins that one. Otherwise every page load's warm-up held a compute slot for
seconds and a player's replay, judge or lock queued behind it.

    GET  /api/wyrmsight/campaign        chapters and puzzle summaries, mentors, lexicon, content hash, a new save
    GET  /api/wyrmsight/puzzle/{id}     brief, prediction form, slate answers, unlocked controls, hint tiers
    POST /api/wyrmsight/judge           {save, puzzle, candidate?, answers?, prediction, hints_used?} -> verdict
    POST /api/wyrmsight/lock            same body [, rationale] [, reopened_by] -> {save, verdict, requests}; refused unless
                                        it passes
    GET  /api/wyrmsight/lesson/{id}     a lesson: story, sections, equation cards with engine numbers filled in
    GET  /api/wyrmsight/spectrum        ?t=305&t=1500[&lo=8&hi=12]: blackbody curves, peaks and band shares (engine Planck)
    POST /api/wyrmsight/check           {puzzle, answers, hints_used?} for a guided (ungraded) step: always shows working
    POST /api/wyrmsight/preview         {save, puzzle, candidate?} -> reach and SNR per step, envelope notices; no grade
    POST /api/wyrmsight/attribution     {save, puzzle, candidate?} -> reach split by stage, first step against each later one
    POST /api/wyrmsight/warm            {chapter} -> warms the engine's caches for that chapter's puzzles (grades nothing)
    POST /api/wyrmsight/replay          {save, force_regrade?} -> configs per page, progress, regrade report, save
    POST /api/wyrmsight/export/trade-study  {save} -> {format: "markdown", filename, text}
    GET  /api/wyrmsight/codex/{id}      a breed's codex page with engine figures

``lock`` grades the design again rather than trusting a verdict sent by the browser, so a save only ever holds passed
decisions. After the lock it runs the change-request engine (``irsense.wyrmsight.requests``): ``requests`` lists the
requests fired (a scripted request's pass report too), and the save's ``pending_requests`` keeps the ones that reopen
decisions. While one is pending, only a reopened decision can be locked, with ``reopened_by`` naming the request.
"""
from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Query, Request

from irsense.wyrmsight import judge as J
from irsense.wyrmsight import ledger as L
from irsense.wyrmsight import model as M
from irsense.wyrmsight import requests as R
from irsense.wyrmsight.loader import load_campaign, page_controls

MAX_RATIONALE = 500


@lru_cache(maxsize=1)
def campaign() -> M.Campaign:
    return load_campaign()


def _text(t: M.Text | None) -> str | None:
    return None if t is None else t.text


def puzzle_summary(p: M.Puzzle) -> dict:
    controls = page_controls(p.page)
    return dict(id=p.id, chapter=p.chapter, title=p.title, type=p.type, page=p.page, mentor=p.mentor, graded=p.graded,
                gradeable=not [x for x in p.placeholders() if not x.startswith("test.")],
                # the unit of each unlocked control, so a locked choice can be written out ("6000 m")
                units={u.id: controls[u.key].get("unit") for u in p.unlocked if u.key and u.key in controls},
                # the earlier puzzles whose locked choices this one tests (a Proving names them on its bench)
                depends_on=list(p.depends_on))


def _carry(c: M.Campaign, p: M.Puzzle) -> dict | None:
    if not J.economy_on(c, p) or not p.steps:
        return None
    from irsense.wyrmsight.economy import load
    drake = J.drake_of(p)
    name = c.breeds[drake].name if drake in c.breeds else drake.replace("-", " ").capitalize()   # a mount need not be hunted
    return dict(drake=name, limit_kg=load().carry_limit_kg[drake])


def puzzle_public(p: M.Puzzle, c: M.Campaign | None = None) -> dict:
    """What the player may see before judging (no misconception text, no prediction resolution, no fairness designs)."""
    from irsense.wyrmsight import teaching as T
    c = c or campaign()
    controls = page_controls(p.page)
    unlocked = []
    for u in p.unlocked:
        e = dict(id=u.id, key=u.key, preset=u.preset, choices=list(u.choices) if u.choices else None, min=u.min, max=u.max)
        if u.key:
            e["control"] = controls[u.key]
            if e["control"]["type"] == "float_or_choice":       # unlocked as a number only (Chapter 4's integration time)
                e["control"] = {k: v for k, v in e["control"].items() if k != "choices"} | {"type": "float"}
        unlocked.append(e)
    return dict(**puzzle_summary(p), brief=_text(p.brief),
                predict=dict(kind=p.predict.kind, prompt=_text(p.predict.prompt),
                             choices=list(p.predict.choices) if p.predict.choices else None, unit=p.predict.unit,
                             reasons=[dict(id=r.id, text=_text(r.text)) for r in p.predict.reasons]),   # notes wait for the debrief
                answer=[dict(id=a.id, kind=a.kind, metric=a.metric, prompt=_text(a.prompt), unit=a.unit, args=dict(a.args),
                             tolerance={k: v for k, v in (("rel", a.tolerance.rel), ("abs", a.tolerance.abs))
                                        if v is not None and not M.is_placeholder(v)}) for a in p.answer],
                unlocked=unlocked, steps=[s.label for s in p.steps], locks=list(p.locks), placeholders=p.placeholders(),
                # what the customer asks for is part of the brief (task 10 fresh-reader check)
                requirement=[dict(metric=r.metric, op=r.op, value=r.value, steps=list(r.steps or ()) or None)
                             for r in p.requirement if not M.is_placeholder(r.value)],
                story=_text(p.story), teaches=list(p.teaches),
                # Chapter 3 on: the drake's carry limit is part of what the customer asks (economy.yaml, a game rule)
                carry=_carry(c, p),
                # UX item 4: hints and the working are free in a learning chapter; the stars rule is shown once
                learning=J.is_learning(c, p), stars_note=J.stars_note(c, p),
                hints=[h["text"] for h in T.hint_ladder(c, p)], hint_ladder=T.hint_ladder(c, p),
                # in_use: the equation computes one of the slate's answers (shown beside the slate; the rest are
                # "other reference", UX item 1)
                equations=[T.equation_card(c.equations[e], p) | dict(support=list(p.support.get(e, ())),
                                                                  in_use=c.equations[e].formula in {a.metric for a in p.answer})
                           for e in p.needs],
                method=T.method(p.method),
                # the Prologue's last step: the Artificer's charge, shown before Chapter 1 begins
                handoff=None if p.handoff is None else dict(title=p.handoff.title, story=p.handoff.story.text))


def make_router(json_body: Callable[[Request], Awaitable[dict]], compute: Callable[..., Awaitable[Any]],
                api_error: type[Exception]) -> APIRouter:
    r = APIRouter(prefix="/api/wyrmsight")

    def parse_save(raw) -> M.SaveGame:
        try:
            return L.save_from_dict(raw, campaign())
        except L.LedgerError as e:
            raise api_error(f"save: {e}") from None

    def parse_common(body: dict) -> dict:
        pid = body.get("puzzle")
        if not isinstance(pid, str) or pid not in campaign().puzzles:
            raise api_error(f"unknown puzzle {pid!r}")
        for k in ("candidate", "answers"):
            if body.get(k) is not None and not isinstance(body[k], dict):
                raise api_error(f"{k} must be an object")
        hints = body.get("hints_used", 0)
        if isinstance(hints, bool) or not isinstance(hints, int):
            raise api_error("hints_used must be an integer")
        sw = body.get("show_working", False)
        if not isinstance(sw, bool):
            raise api_error("show_working must be true or false")
        return dict(candidate=body.get("candidate") or {}, answers=body.get("answers") or {},
                    prediction=body.get("prediction"), hints_used=hints, show_working=sw, reason=body.get("reason"))

    async def run_judge(save: M.SaveGame, pid: str, kw: dict) -> dict:
        try:
            led = L.Ledger(save.ledger)
            return await compute(J.judge, campaign(), led, pid, extra_steps=R.added_steps(campaign(), led, pid), **kw)
        except J.JudgeError as e:
            raise api_error(str(e)) from None

    def chapter_public(c: M.Campaign, ch: M.Chapter) -> dict:
        return dict(id=ch.id, number=ch.number, title=ch.title, beat=_text(ch.beat), proving=ch.proving,
                    prologue=ch.prologue, puzzles=[puzzle_summary(c.puzzles[pid]) for pid in ch.puzzles],
                    # a side quest opens on the lock of this Proving; None for a main chapter
                    quest_after=ch.quest_after,
                    sequence=[dict(kind=k, id=x, title=(c.lessons[x] if k == "lesson" else c.puzzles[x]).title,
                                   mentor=(c.lessons[x] if k == "lesson" else c.puzzles[x]).mentor)
                              for k, x in ch.sequence],
                    outro=None if ch.outro is None else dict(
                        title=ch.outro.title, mentor=ch.outro.mentor, story=ch.outro.story.text,
                        voices=[dict(mentor=v.mentor, text=v.text.text) for v in ch.outro.voices]))

    @r.get("/campaign")
    def get_campaign():
        c = campaign()
        return dict(id=c.id, version=c.version, title=c.title, content_hash=c.content_hash,
                    chapters=[chapter_public(c, ch) for ch in c.chapters],
                    side_quests=[chapter_public(c, ch) for ch in c.side_quests],
                    # Chapters 5 to 7, told after the last Proving: scenes only, nothing to judge
                    story_chapters=[dict(id=x.id, number=x.number, title=x.title, beat=_text(x.beat),
                                         scenes=[dict(title=s.title, mentor=s.mentor, place=s.place, story=s.story.text,
                                                      voices=[dict(mentor=v.mentor, text=v.text.text) for v in s.voices])
                                                 for s in x.scenes]) for x in c.story_chapters],
                    mentors={m.id: dict(name=m.name, role=m.role) for m in c.mentors.values()},
                    lexicon=[dict(term=e.term, real=e.real, key=e.key, preset=e.preset, output=e.output, page=e.page)
                             for e in c.lexicon],
                    codex=[dict(id=b.id, name=b.name, kind="breed") for b in c.breeds.values()],
                    new_save=L.save_to_dict(L.new_save(c)))

    @r.get("/puzzle/{pid}")
    def get_puzzle(pid: str):
        p = campaign().puzzles.get(pid)
        if p is None:
            raise HTTPException(404, f"unknown puzzle {pid!r}")
        return puzzle_public(p)

    @r.post("/judge")
    async def post_judge(request: Request):
        body = await json_body(request)
        save = parse_save(body.get("save"))
        kw = parse_common(body)
        return await run_judge(save, body["puzzle"], kw)

    @r.get("/lesson/{lid}")
    def get_lesson(lid: str):
        from irsense.wyrmsight import teaching as T
        c = campaign()
        ls = c.lessons.get(lid)
        if ls is None:
            raise HTTPException(404, f"unknown lesson {lid!r}")
        return T.lesson(c, ls)

    @r.get("/spectrum")
    def get_spectrum(t: list[float] = Query(...), lo: float | None = None, hi: float | None = None):
        # about 2 ms, so it runs inline rather than in the IRST compute slots (a lesson slider calls it often)
        from irsense.wyrmsight import teaching as T
        if (lo is None) != (hi is None):
            raise api_error("give both lo and hi, or neither")
        try:
            return T.spectrum(list(t), (lo, hi) if lo is not None else None)
        except ValueError as e:
            raise api_error(str(e)) from None

    @r.post("/check")
    async def post_check(request: Request):
        body = await json_body(request)
        kw = parse_common(body)
        if campaign().puzzles[body["puzzle"]].graded:
            raise api_error("this puzzle is graded: use /judge with a save and a prediction")
        if body.get("prediction") is not None or body.get("candidate"):
            raise api_error("a guided step takes answers only")
        return await run_judge(L.new_save(campaign()), body["puzzle"], kw)

    @r.post("/lock")
    async def post_lock(request: Request):
        body = await json_body(request)
        save = parse_save(body.get("save"))
        kw = parse_common(body)
        if not campaign().puzzles[body["puzzle"]].graded:
            raise api_error("a guided step is not recorded in the ledger")
        # optional since the ledger left the screen (Zach, 2026-12-13): the game sends the prediction's reason, if any
        rationale = body.get("rationale", "")
        if rationale is None:
            rationale = ""
        if not isinstance(rationale, str):
            raise api_error("rationale must be a string")
        if len(rationale) > MAX_RATIONALE:
            raise api_error(f"rationale over {MAX_RATIONALE} characters")
        pid = body["puzzle"]
        c = campaign()
        reopened_by = body.get("reopened_by")
        if reopened_by is not None:
            req = next((q for q in save.pending_requests if isinstance(q, dict) and q.get("id") == reopened_by), None)
            allowed = [] if req is None else list(req.get("reopens") or []) + list(((req.get("offer_reference") or {}).get("designs") or {}))
            if pid not in allowed:
                raise api_error(f"no open change request {reopened_by!r} reopens {pid}")
        elif save.pending_requests:
            open_ids = [q.get("id") for q in save.pending_requests if isinstance(q, dict)]
            raise api_error(f"a change request is open ({', '.join(map(str, open_ids))}): re-lock a reopened decision first")
        verdict = await run_judge(save, pid, kw)
        if not verdict["passed"]:
            raise api_error("only a design that passes can be locked")
        e = verdict["entry"]
        try:
            led = L.Ledger(save.ledger).lock(c.puzzles[pid], kw["candidate"], rationale=rationale.strip(),
                                             prediction=e["prediction"], result=e["result"], hints_used=kw["hints_used"],
                                             answers=kw["answers"] or None,
                                             reopened_by=reopened_by, campaign=c)
        except L.LedgerError as ex:
            raise api_error(str(ex)) from None
        try:
            requests = await compute(R.after_lock, c, led, pid)
        except J.JudgeError as ex:
            raise api_error(str(ex)) from None
        pend = R.pending(requests)
        if pend:
            first = (pend[0]["reopens"] or list(pend[0]["offer_reference"]["designs"]))[0]
            position = dict(chapter=c.puzzles[first].chapter, puzzle=first, state="change_request")
        else:
            # the next puzzle of this run; a finished side quest hands back to the main campaign
            nxt = next((q for q in c.order_for(c.puzzles[pid]) + c.puzzle_order() if led.active_entry(q) is None), None)
            position = dict(chapter=c.puzzles[nxt].chapter if nxt else c.puzzles[pid].chapter, puzzle=nxt,
                            state="brief" if nxt else "lock")
        new = M.SaveGame(campaign=save.campaign, engine=save.engine, ledger=led.entries, player=save.player,
                         position=position, pending_requests=tuple(pend))
        return dict(save=L.save_to_dict(new), verdict=verdict, requests=requests)

    @r.post("/preview")
    async def post_preview(request: Request):
        body = await json_body(request)
        save = parse_save(body.get("save"))
        kw = parse_common(body)
        c = campaign()
        led = L.Ledger(save.ledger)
        try:
            return await compute(J.preview, c, led, body["puzzle"], candidate=kw["candidate"],
                                 extra_steps=R.added_steps(c, led, body["puzzle"]))
        except J.JudgeError as e:
            raise api_error(str(e)) from None

    @r.post("/attribution")
    async def post_attribution(request: Request):
        body = await json_body(request)
        save = parse_save(body.get("save"))
        kw = parse_common(body)
        c = campaign()
        p = c.puzzles[body["puzzle"]]
        probs = J.candidate_problems(p, kw["candidate"])
        if probs:
            raise api_error("; ".join(probs))
        led = L.Ledger(save.ledger)
        return await compute(J.step_attribution, c, led, p.id, kw["candidate"], R.added_steps(c, led, p.id))

    @r.post("/warm")
    async def post_warm(request: Request):
        body = await json_body(request)
        ch = body.get("chapter")
        if isinstance(ch, bool) or not isinstance(ch, int) or ch not in {x.number for x in campaign().all_chapters()}:
            raise api_error("chapter must be a chapter number")
        task = warming.get(ch)
        if task is None:
            task = warming[ch] = asyncio.ensure_future(run_warm(ch))
            task.add_done_callback(lambda _t, ch=ch: warming.pop(ch, None))
        return await asyncio.shield(task)    # a closed page cancels only its own wait, not the shared warm-up

    warm_lane = asyncio.Lock()
    warming: dict[int, asyncio.Future] = {}

    async def run_warm(ch: int) -> dict:
        async with warm_lane:
            return await asyncio.to_thread(J.warm, campaign(), ch)

    @r.post("/replay")
    async def post_replay(request: Request):
        from irsense.wyrmsight.replay import replay
        body = await json_body(request)
        save = parse_save(body.get("save"))
        force = body.get("force_regrade", False)
        if not isinstance(force, bool):
            raise api_error("force_regrade must be true or false")
        out = await compute(replay, campaign(), save, force=force)
        out["save"] = L.save_to_dict(out["save"])
        return out

    @r.post("/export/trade-study")
    async def post_export(request: Request):
        from irsense.wyrmsight.export import trade_study
        body = await json_body(request)
        save = parse_save(body.get("save"))
        return dict(format="markdown", filename="wyrmsight-trade-study.md", text=trade_study(campaign(), save))

    @r.get("/codex/{cid}")
    def get_codex(cid: str):
        from irsense.wyrmsight import teaching as T
        try:
            return T.codex(campaign(), cid)
        except KeyError:
            raise HTTPException(404, f"unknown codex entry {cid!r}") from None

    return r
