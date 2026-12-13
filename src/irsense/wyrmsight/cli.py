"""``irsense wyrmsight <command>``: content tooling for the campaign (technical doc, "Content pipeline and tooling").

Slice one so far: ``check``, ``solve`` and ``freeze``. ``play-test`` and ``export`` arrive with tasks 6 and 9.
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
    a = ap.parse_args(argv)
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
            ps = list(campaign.puzzles.values())
            n_p = sum(p.graded for p in ps)
            print(f"{campaign.title} {campaign.version}: {len(campaign.chapters)} chapters, {n_p} puzzles "
                  f"({sum(p.is_proving for p in ps)} Provings), {len(ps) - n_p} guided steps, {len(campaign.lessons)} lessons, "
                  f"{len(campaign.concepts)} concepts, {len(campaign.equations)} equations, {len(campaign.requests)} change requests, "
                  f"{len(campaign.lexicon)} lexicon terms; content {campaign.content_hash[:12]}")
        print(f"{len(errors)} error(s), {len(warnings)} placeholder warning(s)")
        return 1 if errors or campaign is None else 0
    return 2
