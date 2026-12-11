"""Cache correctness: a cached evaluation must equal an uncached one exactly."""
import numpy as np
import pytest

from irsense import cache, engine
from irsense.config import Config

BASE = {"platform": {"ranges": {"start_km": 4.0, "stop_km": 25.0, "num": 8}}}

# (config key path, sampler) covering every stage: sensor, detection, weather, geometry, band, site, scene
PERTURBATIONS = [
    ("detector.read_noise_e", lambda r: float(r.uniform(5, 200))),
    ("detector.qe_peak", lambda r: float(r.uniform(0.4, 0.9))),
    ("detector.integration_time_ms", lambda r: "auto" if r.random() < 0.5 else float(r.uniform(0.5, 8))),
    ("optics.aperture_diameter_m", lambda r: float(r.uniform(0.05, 0.25))),
    ("optics.jitter_urad_rms", lambda r: float(r.uniform(1, 20))),
    ("processing.pfa_per_pixel", lambda r: float(10 ** r.uniform(-8, -3))),
    ("processing.phase_mode", lambda r: str(r.choice(["mean", "worst", "best"]))),
    ("atmosphere.visibility_km", lambda r: float(r.uniform(3, 40))),
    ("atmosphere.rh_pct", lambda r: float(r.uniform(10, 95))),
    ("atmosphere.cn2_surface", lambda r: float(10 ** r.uniform(-15.5, -13))),
    ("atmosphere.rain_rate_mm_hr", lambda r: float(r.choice([0.0, 2.0, 8.0]))),
    ("atmosphere.wind_ms", lambda r: float(r.uniform(0.5, 8))),
    ("platform.altitude_agl_m", lambda r: float(r.uniform(500, 3900))),
    ("platform.los_azimuth_deg", lambda r: float(r.uniform(0, 360))),
    ("band.lambda_max_um", lambda r: float(r.uniform(4.4, 5.0))),
    ("site.local_hour", lambda r: float(r.uniform(0, 24))),
    ("site.lat_deg", lambda r: float(r.uniform(0, 60))),
    ("scene.background", lambda r: str(r.choice(["grass", "sand", "asphalt", "water"]))),
    ("scene.target.temperature_mode", lambda r: str(r.choice(["thermal", "delta_t", "absolute"]))),
    ("scene.target.height_m", lambda r: float(r.uniform(1, 5))),
]


def _override(path, value):
    out = cur = {}
    keys = path.split(".")
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value
    return out


def _merge(a, b):
    for k, v in b.items():
        a[k] = _merge(a.get(k, {}), v) if isinstance(v, dict) else v
    return a


def _random_configs(n, seed):
    rng = np.random.default_rng(seed)
    base = Config.from_dict(BASE)
    out = []
    for _ in range(n):
        ov = {}
        for i in rng.choice(len(PERTURBATIONS), size=rng.integers(1, 4), replace=False):
            path, sample = PERTURBATIONS[i]
            _merge(ov, _override(path, sample(rng)))
        out.append(base.with_overrides(ov))
    return out


def _assert_identical(a, b):
    np.testing.assert_array_equal(a.range_km, b.range_km)
    assert a.data.keys() == b.data.keys()
    for k in a.data:
        np.testing.assert_array_equal(a.data[k], b.data[k], err_msg=k)       # NaN == NaN for array_equal
    assert a.fom.keys() == b.fom.keys()
    for k in a.fom:
        assert (a.fom[k] == b.fom[k]) or (np.isnan(a.fom[k]) and np.isnan(b.fom[k])), k
    assert a.meta == b.meta


def test_stable_hash_is_order_independent_and_exact():
    assert cache.stable_hash({"a": 1, "b": [1.0, 2.0]}) == cache.stable_hash({"b": [1.0, 2.0], "a": 1})
    assert cache.stable_hash({"x": 0.1}) != cache.stable_hash({"x": 0.1 + 1e-17 * 2 ** 5})
    assert cache.stable_hash(np.array([1.0, np.nan])) == cache.stable_hash(np.array([1.0, np.nan]))


def test_cached_equals_uncached_under_random_perturbations(fresh_caches):
    cfgs = _random_configs(14, seed=1234)
    rng = np.random.default_rng(99)
    warm = {}
    for i in rng.permutation(len(cfgs)):              # random order, interleaving preview and full runs
        if rng.random() < 0.5:
            engine.evaluate(cfgs[i], fidelity="preview")
        warm[i] = engine.evaluate(cfgs[i])
    for i in rng.permutation(len(cfgs)):              # again, now from warm caches
        _assert_identical(engine.evaluate(cfgs[i]), warm[i])
    with cache.disabled():
        for i, c in enumerate(cfgs):
            _assert_identical(engine.evaluate(c), warm[i])


def test_preview_paths_are_reused_by_the_full_run(fresh_caches):
    cfg = Config.from_dict(BASE)
    full_first = engine.evaluate(cfg)
    cache.clear_all()
    prev = engine.evaluate(cfg, fidelity="preview")
    assert prev.range_km.size == 5 and prev.range_km[-1] == full_first.range_km[-1]
    full = engine.evaluate(cfg)
    assert full.timing["path_cache_hits"] == prev.range_km.size
    _assert_identical(full, full_first)
    # with the full thermal state cached, preview values equal the full ones at the preview ranges
    prev2 = engine.evaluate(cfg, fidelity="preview")
    idx = np.searchsorted(full.range_km, prev2.range_km)
    for k in full.data:
        np.testing.assert_array_equal(prev2.data[k], full.data[k][idx], err_msg=k)


def test_cached_arrays_are_read_only(fresh_caches):
    cfg = Config.from_dict(BASE)
    at, _ = engine.atmos_stage(cfg)
    with pytest.raises(ValueError):
        at.sky_table[0, 0] = 0.0
    paths, _ = engine.path_stage(cfg, at, [5.0])
    with pytest.raises(ValueError):
        paths[0].tau[0] = 0.0


def test_edits_only_invalidate_the_stages_they_read(fresh_caches):
    cfg = Config.from_dict(BASE)
    engine.evaluate(cfg)
    r = engine.evaluate(cfg.with_overrides({"detector": {"read_noise_e": 77.0}}))
    assert r.timing["thermal_cached"] and r.timing["atmosphere_cached"] and r.timing["path_cache_hits"] == 8
    r = engine.evaluate(cfg.with_overrides({"atmosphere": {"visibility_km": 9.0}}))
    assert r.timing["thermal_cached"] and not r.timing["atmosphere_cached"] and r.timing["path_cache_hits"] == 0
    r = engine.evaluate(cfg.with_overrides({"atmosphere": {"cn2_surface": 5e-14}}))
    assert r.timing["thermal_cached"] and r.timing["atmosphere_cached"] and r.timing["path_cache_hits"] == 0
    r = engine.evaluate(cfg.with_overrides({"site": {"local_hour": 9.0}}))
    assert r.timing["thermal_cached"] and not r.timing["atmosphere_cached"]
    r = engine.evaluate(cfg.with_overrides({"scene": {"background": "sand"}}))
    assert not r.timing["thermal_cached"] and r.timing["atmosphere_cached"] and r.timing["path_cache_hits"] == 8
