"""Every guided scenario's claim must hold in the model (CI guard for the teaching text)."""
import pytest
from scipy.stats import norm

from irsense import engine, guided, validity
from irsense.config import control_schema


@pytest.mark.parametrize("s", guided.SCENARIOS, ids=[s["id"] for s in guided.SCENARIOS])
def test_scenario_claim_holds(s):
    r = guided.ranges(s)
    for ok, why in guided.check(s, r):
        assert ok, f"{s['id']}: {why}; ranges {r}"


def test_scenario_count_and_configs_are_valid():
    assert 5 <= len(guided.SCENARIOS) <= 8
    assert len({s["id"] for s in guided.SCENARIOS}) == len(guided.SCENARIOS)
    keys = {c["key"] for c in control_schema()["controls"]}

    def leaves(d, p=""):
        for k, v in d.items():
            q = f"{p}.{k}" if p else k
            if isinstance(v, dict) and q not in keys:
                yield from leaves(v, q)
            else:
                yield q
    for s in guided.SCENARIOS:
        assert len(s["steps"]) >= 2
        for i, st in enumerate(s["steps"]):
            guided.config(s, i)                                   # validates
            for k in leaves(guided.merge(s["base"], st["overrides"])):
                assert k in keys, (s["id"], k)


def test_crossover_step_is_at_the_model_crossover():
    s = next(x for x in guided.SCENARIOS if x["id"] == "crossover")
    hours = engine.diurnal(guided.config(s, 0))["crossover_hours"]
    assert min(abs(h - 19.3) for h in hours) < 0.25, hours


def test_pfa_thresholds_quoted_in_the_question():
    s = next(x for x in guided.SCENARIOS if x["id"] == "pfa")
    assert guided.config(s, 0).processing.detect_polarity == "both"
    assert f"{norm.isf(1e-4 / 2):.1f}" == "3.9" and f"{norm.isf(1e-8 / 2):.1f}" == "5.7"
    assert "3.9" in s["question"] and "5.7" in s["question"]


def test_ground_turbulence_scenario_is_flagged_outside_the_validated_altitude():
    s = next(x for x in guided.SCENARIOS if x["id"] == "turbulence-ifov")
    assert any("platform.altitude_agl_m" in n["keys"] for n in validity.check(guided.config(s, 0)))


@pytest.mark.parametrize("s", guided.SCENARIOS, ids=[s["id"] for s in guided.SCENARIOS])
def test_no_step_saturates(s):
    import numpy as np
    for i in range(len(s["steps"])):
        wf = engine.evaluate(guided.config(s, i))["well_fill"]
        assert np.nanmax(wf) <= 1.0, (s["id"], i, np.nanmax(wf))
