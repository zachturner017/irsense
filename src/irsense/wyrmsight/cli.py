"""``irsense wyrmsight <command>``: content tooling for the campaign (technical doc, "Content pipeline and tooling").

Slice one: ``check``, ``solve``, ``freeze`` and ``export``. ``play-test`` waits for task 10.
"""
from __future__ import annotations

import argparse
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="irsense wyrmsight", description="Wyrmsight campaign tooling")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="load all campaign content and report every error and placeholder, with file and line")
    c.add_argument("--data", default=None, help="content directory (default: the packaged campaign)")
    c.add_argument("-q", "--quiet", action="store_true", help="list errors only; count the placeholders")
    for name, text in (("solve", "judge every candidate design from the reference ledger and show the pass region"),
                       ("freeze", "solve, then write the requirement value and fairness designs into the YAML")):
        sp = sub.add_parser(name, help=text)
        sp.add_argument("puzzle", help="puzzle id, e.g. ch2-p3-climb")
        sp.add_argument("--data", default=None, help="content directory (default: the packaged campaign)")
    e = sub.add_parser("export", help="build the trade study (Markdown) from a save file")
    e.add_argument("save", help="a .wyrmsight.json save file")
    e.add_argument("-o", "--output", default=None, help="write here instead of standard output")
    a = ap.parse_args(argv)
    if a.cmd == "export":
        from pathlib import Path
        from .export import trade_study
        from .ledger import LedgerError, save_from_json
        from .loader import load_campaign
        campaign = load_campaign()
        try:
            save = save_from_json(Path(a.save).read_text(encoding="utf-8"), campaign)
        except (OSError, LedgerError) as ex:
            print(f"error: {ex}", file=sys.stderr)
            return 1
        text = trade_study(campaign, save)
        if a.output:
            Path(a.output).write_text(text, encoding="utf-8")
        else:
            print(text)
        return 0
    if a.cmd in ("solve", "freeze"):
        from .solve import main as solve_main
        return solve_main(a)

    if a.cmd == "check":
        from .loader import check
        campaign, issues = check(a.data)
        errors = [i for i in issues if i.level == "error"]
        warnings = [i for i in issues if i.level == "warning"]
        for i in errors + ([] if a.quiet else warnings):
            print(i, file=sys.stderr if i.level == "error" else sys.stdout)
        if campaign is not None:
            ps = [p for p in campaign.puzzles.values() if p.quest is None]      # side quests are counted on their own
            main_lessons = sum(len(ch.lessons) for ch in campaign.chapters)
            quests = "".join(f"; side quest {q.title}: {len(q.puzzles)} puzzles, {len(q.lessons)} lessons" for q in campaign.side_quests)
            n_p = sum(p.graded for p in ps)
            print(f"{campaign.title} {campaign.version}: {len(campaign.chapters)} chapters, {n_p} puzzles "
                  f"({sum(p.is_proving for p in ps)} Provings), {len(ps) - n_p} guided steps, {main_lessons} lessons, "
                  f"{len(campaign.concepts)} concepts, {len(campaign.equations)} equations, {len(campaign.requests)} change requests, "
                  f"{len(campaign.lexicon)} lexicon terms{quests}; {len(campaign.story_chapters)} story chapters; content {campaign.content_hash[:12]}")
        print(f"{len(errors)} error(s), {len(warnings)} placeholder warning(s)")
        return 1 if errors or campaign is None else 0
    return 2
