"""Latency budgets for interactive edits (docs/PLAN.md).

Budgets on a laptop-class CPU: sensor and detection edits < 100 ms; weather, geometry and band
edits < 400 ms; thermal, site and material edits < 2 s.  Each test warms the caches with the base
config, then times the first full evaluation after a *new* edit (never seen before, so its own
stages are cold).  Best of three distinct edits must beat 2 x budget; the margin absorbs slower CI
machines.  ``measure_edit_latencies`` is also used to print the table in the Phase 1 report.
"""
import time
from pathlib import Path

import pytest

from irsense import engine
from irsense.config import Config

ROOT = Path(__file__).resolve().parents[1]
MARGIN = 2.0

# class -> (budget s, [(label, key path, three distinct new values)])
EDITS = {
    "sensor": (0.100, [
        ("read noise", "detector.read_noise_e", [41.0, 57.0, 83.0]),
        ("aperture", "optics.aperture_diameter_m", [0.16, 0.17, 0.18]),
        ("Pfa", "processing.pfa_per_pixel", [1e-5, 2e-5, 3e-5]),
    ]),
    "weather / geometry / band": (0.400, [
        ("visibility", "atmosphere.visibility_km", [11.0, 12.0, 13.0]),
        ("relative humidity", "atmosphere.rh_pct", [61.0, 62.0, 63.0]),
        ("Cn²", "atmosphere.cn2_surface", [2e-14, 3e-14, 4e-14]),
        ("sensor altitude", "platform.altitude_agl_m", [3100.0, 3200.0, 3300.0]),
        ("filter cut-off", "band.lambda_max_um", [4.8, 4.7, 4.6]),
        ("local hour", "site.local_hour", [10.0, 11.0, 12.0]),
    ]),
    "thermal / site / material": (2.0, [
        ("background material", "scene.background", ["sand", "asphalt", "dry_soil"]),
        ("latitude", "site.lat_deg", [40.0, 41.0, 42.0]),
        ("target internal heat", "scene.target.internal_heat_w_m2", [100.0, 200.0, 300.0]),
    ]),
}


def _override(path, value):
    out = cur = {}
    keys = path.split(".")
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value
    return out


def base_config() -> Config:
    return Config.from_yaml(ROOT / "configs" / "mwir_uav_baseline.yaml").with_overrides({})


def measure_edit(base: Config, path: str, values, fidelity: str = "full") -> float:
    """Best-of-N wall time [s] of the first evaluation after each edit (base stages warm)."""
    engine.evaluate(base)
    best = float("inf")
    for v in values:
        c = base.with_overrides(_override(path, v))
        engine.evaluate(base)                     # keep the base warm; the edit itself is cold
        t0 = time.perf_counter()
        engine.evaluate(c, fidelity=fidelity)
        best = min(best, time.perf_counter() - t0)
    return best


def measure_edit_latencies(fidelity: str = "full") -> list[tuple[str, str, float, float]]:
    base = base_config()
    rows = []
    for cls, (budget, edits) in EDITS.items():
        for label, path, values in edits:
            rows.append((cls, label, budget, measure_edit(base, path, values, fidelity)))
    return rows


@pytest.mark.parametrize("cls", list(EDITS))
def test_latency_budget(cls, fresh_caches):
    budget, edits = EDITS[cls]
    base = base_config()
    for label, path, values in edits:
        t = measure_edit(base, path, values)
        assert t < MARGIN * budget, f"{cls} edit '{label}' took {t * 1e3:.0f} ms (budget {budget * 1e3:.0f} ms x {MARGIN})"


# ----------------------------------------------------------------------------- Wyrmsight (technical doc, budgets)
WYRMSIGHT = {"preview": 1.0, "judge": 2.0, "lock": 2.0}


def test_wyrmsight_budgets(fresh_caches):
    """After the chapter warm-up (which the view starts while the brief is read), a new hour on 1.3 previews within
    1 s, the First Proving's two steps judge within 2 s, and locking it with the redeploy request re-run within 2 s.
    Each edit is one the warm-up has not seen."""
    from irsense.wyrmsight import judge as J
    from irsense.wyrmsight import requests as R
    from irsense.wyrmsight.loader import load_campaign
    from irsense.wyrmsight.solve import reference_ledger
    camp = load_campaign()
    J.warm(camp, 1)
    led13, ledp = reference_ledger(camp, "ch1-p3-roosting"), reference_ledger(camp, "ch1-proving")

    def best(f, args):
        out = float("inf")
        for a in args:
            t0 = time.perf_counter()
            f(a)
            out = min(out, time.perf_counter() - t0)
        return out

    t = best(lambda h: J.preview(camp, led13, "ch1-p3-roosting", candidate={"site.local_hour": h}), [8.25, 15.75, 21.5])
    assert t < MARGIN * WYRMSIGHT["preview"], f"preview took {t * 1e3:.0f} ms"
    t = best(lambda b: J.judge(camp, ledp, "ch1-proving", candidate={"band": b}, prediction="LWIR"), ["MWIR", "LWIR"])
    assert t < MARGIN * WYRMSIGHT["judge"], f"judge took {t * 1e3:.0f} ms"
    locked = ledp.lock(camp.puzzles["ch1-proving"], {"band": "LWIR"}, campaign=camp)
    t0 = time.perf_counter()
    R.after_lock(camp, locked, "ch1-proving")
    t = time.perf_counter() - t0
    assert t < MARGIN * WYRMSIGHT["lock"], f"lock's change-request run took {t * 1e3:.0f} ms"


if __name__ == "__main__":
    from irsense import cache
    for fid in ("preview", "full"):
        cache.clear_all()
        print(f"\n{fid} fidelity (24 ranges full, 13 preview)")
        for cls, label, budget, t in measure_edit_latencies(fid):
            print(f"  {cls:28s} {label:22s} {t * 1e3:7.0f} ms   budget {budget * 1e3:5.0f} ms")
