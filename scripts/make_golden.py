"""Regenerate the golden-result snapshots in tests/golden/ (one JSON per example config).

Run only when a result change is intended and reviewed:  python scripts/make_golden.py
Each file holds, per scenario, every array of ``Scenario.evaluate()`` plus ``fom`` and ``meta``,
written with ``repr`` floats so values round-trip exactly.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from irsense.config import Config  # noqa: E402
from irsense.performance import Scenario  # noqa: E402

CONFIGS = ["mwir_uav_baseline", "lwir_microbolometer", "mwir_uav_dusk_stress"]
GOLDEN_DIR = ROOT / "tests" / "golden"                  # Phase 0, LOWTRAN7-fitted model
GOLDEN_LBLRTM_DIR = ROOT / "tests" / "golden_lblrtm"    # Phase 4, LBLRTM-fitted model (the shipped one)


def scenario_configs(cfg: Config) -> dict[str, Config]:
    """Same expansion as ``report.run``: one Config per named scenario override block."""
    out = {}
    for s in cfg.scenarios:
        s = dict(s)
        name = s.pop("name", f"scenario{len(out) + 1}")
        out[name] = cfg.with_overrides(s)
    return out or {"base": cfg}


def _num(v):
    v = float(v)
    return None if math.isnan(v) else v


def snapshot(cfg: Config) -> dict:
    res = Scenario(cfg).evaluate()
    return {
        "range_km": [_num(x) for x in res.range_km],
        "data": {k: [_num(x) for x in np.asarray(v)] for k, v in res.data.items()},
        "fom": {k: _num(v) for k, v in res.fom.items()},
        "meta": {k: (_num(v) if isinstance(v, (int, float, np.floating)) else v) for k, v in res.meta.items()},
    }


def main() -> None:
    """``make_golden.py`` rewrites the Phase 4 (shipped model) set; ``--phase0`` the LOWTRAN7 one."""
    from irsense import atmosphere as atm
    phase0 = "--phase0" in sys.argv
    out = GOLDEN_DIR if phase0 else GOLDEN_LBLRTM_DIR
    out.mkdir(parents=True, exist_ok=True)
    with (atm.use_band_model(atm.LOWTRAN7_BAND_MODEL_FILE) if phase0 else _nullcontext()):
        for name in CONFIGS:
            cfg = Config.from_yaml(ROOT / "configs" / f"{name}.yaml")
            snap = {n: snapshot(c) for n, c in scenario_configs(cfg).items()}
            (out / f"{name}.json").write_text(json.dumps(snap, indent=1, sort_keys=True) + "\n")
            print(f"wrote {out.relative_to(ROOT)}/{name}.json ({len(snap)} scenarios)")


from contextlib import nullcontext as _nullcontext  # noqa: E402


if __name__ == "__main__":
    main()
