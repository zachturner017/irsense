"""The trade study: a short Markdown report built from the save's ledger (game design doc, "End of campaign";
technical doc, ``POST /export/trade-study`` and ``irsense wyrmsight export``).

Every decision in the order it was locked, with its design, rationale, prediction and result, then every change
request and what it reopened. It reads only the save and the campaign text: no engine run, so it is instant and the
same save always gives the same report.
"""
from __future__ import annotations

from . import model as M
from .ledger import Ledger


def _design(d: dict) -> str:
    return ", ".join(f"{k} = {v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else f"{k} = {v}"
                     for k, v in d.items()) or "no design choice (answers on the slate)"


def _stars(result: dict | None) -> str:
    s = (result or {}).get("stars") or {}
    return ", ".join(f"{k} {v}" for k, v in s.items()) or "none"


def trade_study(campaign: M.Campaign, save: M.SaveGame) -> str:
    led = Ledger(save.ledger)
    active = {e.seq for e in led.active()}
    eng = save.engine or {}
    lines = [f"# {campaign.title}: trade study", "",
             f"Campaign {campaign.id} {campaign.version}; simulator {eng.get('model_version', 'unknown')}. "
             f"{len(led.active())} decisions locked, {sum(1 for e in save.ledger if e.supersedes is not None)} reopened.", ""]
    for ch in campaign.all_chapters():
        es = [e for e in save.ledger if e.seq in active and e.puzzle in campaign.puzzles
              and campaign.puzzles[e.puzzle].chapter == ch.number]
        if not es:
            continue
        lines += [f"## Side quest: {ch.title}" if ch.quest_after else f"## Chapter {ch.number}: {ch.title}", ""]
        for e in es:
            p = campaign.puzzles[e.puzzle]
            pred = e.prediction or {}
            verdict = "right" if pred.get("correct") is True else "wrong" if pred.get("correct") is False else "not resolved"
            res = e.result or {}
            lines += [f"### {p.title}", "",
                      f"- Decision: {_design(e.design)}",
                      f"- Why: {e.rationale or '(no rationale)'}",
                      f"- Prediction: {pred.get('value')} ({verdict})",
                      f"- Result: {'passed' if res.get('passed') else 'not recorded' if not res else 'not passed'}; "
                      f"stars {_stars(res)}; hints used {e.hints_used}",
                      ""]
    reopened = [e for e in save.ledger if e.supersedes is not None]
    if reopened:
        lines += ["## Change requests", ""]
        for e in reopened:
            old = save.ledger[e.supersedes]
            req = campaign.requests.get(e.reopened_by)
            name = req.title if req is not None else e.reopened_by.replace("design:", "Design change after ")
            title = campaign.puzzles[e.puzzle].title if e.puzzle in campaign.puzzles else e.puzzle
            lines += [f"- {name}: reopened {title}; {_design(old.design)} became {_design(e.design)}. "
                      f"Why: {e.rationale or '(no rationale)'}"]
        lines.append("")
    if save.pending_requests:
        lines += ["## Open change requests", ""]
        lines += [f"- {q.get('id')}: reopens {', '.join(q.get('reopens') or []) or 'nothing'}" for q in save.pending_requests]
        lines.append("")
    return "\n".join(lines)
