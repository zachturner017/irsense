"""Sensitivity curves: range at Pd 0.9 as one control sweeps its typical range."""
import numpy as np

from irsense import sensitivity as sens
from irsense.config import Config


def test_values_follow_typical_range_and_log_flag():
    sw = sens.sweepable()
    v = sens.values_for(sw["atmosphere.visibility_km"])
    assert v[0] == sw["atmosphere.visibility_km"]["typical"][0] and v[-1] == sw["atmosphere.visibility_km"]["typical"][1]
    assert np.allclose(np.diff(np.log(v)), np.diff(np.log(v))[0])          # log-spaced
    ints = sens.values_for(sw["processing.frames_integrated"])
    assert all(isinstance(x, int) for x in ints) and ints == sorted(set(ints))


def test_directions_match_physics():
    sw = sens.sweepable()
    cfg = Config()
    a = sens.sweep_key(cfg, "optics.aperture_diameter_m", sw["optics.aperture_diameter_m"])["points"]
    km = [p["km"] for p in a]
    assert km[-1] > 3 * km[0] and all(y >= x - 1e-9 for x, y in zip(km, km[1:]))   # bigger aperture, longer range
    v = sens.sweep_key(cfg, "atmosphere.visibility_km", sw["atmosphere.visibility_km"])["points"]
    assert v[0]["km"] < v[-1]["km"]                                               # haze shortens range


def test_invalid_points_are_skipped_not_fatal():
    sw = sens.sweepable()
    r = sens.sweep_key(Config(), "band.lambda_min_um", sw["band.lambda_min_um"])   # typical 3-8 um passes the 5 um cut-off
    assert 0 < len(r["points"]) < 7
