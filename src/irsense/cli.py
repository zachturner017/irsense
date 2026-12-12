"""Command-line interface:  python -m irsense <command>"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="irsense", description="Physics-based EO/IR sensor responsivity model")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="evaluate a config and write plots/CSV/HTML report")
    r.add_argument("config"); r.add_argument("-o", "--out", default="out")
    r.add_argument("--no-sweeps", action="store_true"); r.add_argument("--no-validate", action="store_true")
    v = sub.add_parser("validate", help="band-model vs held-out LBLRTM (default) or LOWTRAN7 references")
    v.add_argument("--reference", choices=["lblrtm", "lowtran7"], default="lblrtm")
    c = sub.add_parser("check", help="validate a config file and print the resolved values")
    c.add_argument("config")
    sub.add_parser("materials", help="list built-in ground/target materials")
    sub.add_parser("init", help="write an example config to stdout")
    sub.add_parser("schema", help="print the control schema (JSON) the web UI is generated from")
    w = sub.add_parser("wyrmsight", help="Wyrmsight campaign tooling: check (run 'irsense wyrmsight -h')", add_help=False)
    w.add_argument("args", nargs=argparse.REMAINDER)
    sv = sub.add_parser("serve", help="run the web app / API server (needs the 'web' extra)")
    sv.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1: this machine only)")
    sv.add_argument("--port", type=int, default=8000)
    args = sys.argv[1:] if argv is None else list(argv)
    if args[:1] == ["wyrmsight"]:
        # Entry point, not physics: the game layer is imported here only, lazily (PLAN.md W3). Dispatched before parsing
        # so its own options (-h included) reach its parser.
        from .wyrmsight.cli import main as wyrmsight_main
        return wyrmsight_main(args[1:])
    a = ap.parse_args(args)

    from .config import Config
    if a.cmd == "run":
        from .report import run
        cfg = Config.from_yaml(a.config)
        res = run(cfg, a.out, sweeps_enabled=not a.no_sweeps, validate=not a.no_validate)
        print(f"\nwrote {len(res['figures'])} figures, CSVs, summary.json and report.html to {res['outdir']}")
    elif a.cmd == "validate":
        from .validation import evaluate_lblrtm, load_lblrtm_reference, run_validation
        if a.reference == "lblrtm":
            ref = load_lblrtm_reference()
            if ref is None:
                print("no LBLRTM reference file in this install; nothing is validated against LBLRTM "
                      "(use --reference lowtran7 for the Phase 0 regression)", file=sys.stderr)
                return 1
            out = evaluate_lblrtm(ref)
            print(f"{out['n_cases']} held-out LBLRTM paths; rms per-bin error {out['rms_per_bin']:.4f}")
            for k, b in out["bands"].items():
                print(f"  {k:26s} rms {b['rms']:.4f}  max {b['max_abs']:.4f}  bias {b['bias']:+.4f}  "
                      f"target {b['target']:.2f}  {'met' if b['meets_target'] else 'NOT MET'}")
            return 0
        out = run_validation()
        print(f"{out['n_cases']} held-out LOWTRAN7 paths; rms per-bin error {out['rms_per_bin']:.4f}")
        for k, b in out["bands"].items():
            print(f"  {k:26s} rms {b['rms']:.4f}  max {b['max_abs']:.4f}  bias {b['bias']:+.4f}")
    elif a.cmd == "check":
        import yaml, dataclasses
        cfg = Config.from_yaml(a.config)
        print(yaml.safe_dump(cfg.to_dict(), sort_keys=False))
    elif a.cmd == "materials":
        from .scene import MATERIALS
        print(f"{'name':14s} {'albedo':>6s} {'eps(8-14)':>9s} {'k':>6s} {'rho*c MJ/m3K':>12s} {'beta':>5s}")
        for m in MATERIALS.values():
            print(f"{m.name:14s} {m.albedo:6.2f} {m.eps_broadband():9.3f} {m.k:6.2f} {m.rho_c/1e6:12.2f} {m.beta:5.2f}")
    elif a.cmd == "schema":
        import json
        from .config import control_schema
        print(json.dumps(control_schema(), indent=1, ensure_ascii=False))
    elif a.cmd == "serve":
        try:
            import uvicorn
            from irsense_server import create_app
        except ImportError as e:
            print(f"irsense serve needs the web extra: pip install -e '.[web]'  ({e})", file=sys.stderr)
            return 1
        if a.host not in ("127.0.0.1", "localhost", "::1"):
            print(f"warning: binding to {a.host} exposes the API beyond this machine", file=sys.stderr)
        uvicorn.run(create_app(), host=a.host, port=a.port, ws_max_size=1_000_000, log_level="info")
    elif a.cmd == "init":
        src_cfg = Path(__file__).resolve().parents[2] / "configs"
        if not src_cfg.is_dir():
            src_cfg = Path(__file__).resolve().parents[1] / "irsense_server" / "_bundle" / "configs"
        print((src_cfg / "mwir_uav_baseline.yaml").read_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
