"""Tests for the Phase 4 case design (scripts/lblrtm/cases.py). No AER software needed."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts" / "lblrtm"))
import cases as C  # noqa: E402

SETS = C.all_sets()          # also asserts disjointness


def test_sets_are_nonempty_disjoint_and_reproducible():
    assert all(len(v) > 0 for v in SETS.values())
    again = C.make_cases("val_perturbed")
    assert [C.key(c) for c in again] == [C.key(c) for c in SETS["val_perturbed"]]
    with pytest.raises(AssertionError):
        C.check_disjoint({"a": SETS["train"][:3], "b": SETS["train"][:3]} | {"b": [dict(SETS["train"][0], split="b")]})


def test_scope_limits():
    for name, cs in SETS.items():
        for c in cs:
            assert 0.0 <= c["h1"] <= 15.0, (name, c)
            if c["kind"] in ("horizontal", "air"):
                assert 0.3 <= c["rng"] <= C.MAX_PATH_KM
            if c["kind"] == "air":
                assert 0.0 <= c["h2"] <= 15.0 and c["h1"] != c["h2"]
            assert 0 <= c["model"] < 6


def test_every_case_builds_an_engine_path_with_the_stated_end_altitude():
    for cs in SETS.values():
        for c in cs[::7]:
            g = C.geometry_for(c)
            assert g.z_km[0] == pytest.approx(c["h1"], abs=1e-6)
            if c["kind"] == "down":
                assert g.z_km[-1] == pytest.approx(0.0, abs=0.05)
            if c["kind"] == "air":
                assert g.z_km[-1] == pytest.approx(c["h2"], abs=0.05)


def test_validation_sets_cover_what_the_training_grid_does_not():
    # the held-out grids share no altitude or range with training
    for k in ("H", "R", "DOWN_H", "DOWN_D", "AIR_H1", "AIR_H2", "AIR_R", "UP_H", "UP_D"):
        assert not set(C.TRAIN[k]) & set(C.VAL[k]), k
    assert all(c["h1"] >= 10 and c["h2"] >= 10 and c["rng"] >= 100 for c in SETS["val_long"])
    assert all(c["dT0"] is not None and c["rh0"] is not None for c in SETS["val_perturbed"])
    assert all(c["dT0"] is None and c["rh0"] is None for c in SETS["train"] + SETS["val"])


def test_perturbed_profile_changes_surface_temperature_and_humidity_as_asked():
    c = next(c for c in SETS["val_perturbed"] if c["kind"] == "horizontal")
    ref = C.atm.Profile.from_afgl(C.MODEL_NAMES[c["model"]])
    p = C.profile_for(c)
    assert p.T_k[0] == pytest.approx(ref.T_k[0] + c["dT0"], abs=1e-9)
    assert p.rho_w[0] / C.atm.sat_vapor_density(p.T_k[0]) == pytest.approx(c["rh0"], rel=1e-9)
    assert p.T_k[-1] == pytest.approx(ref.T_k[-1], abs=1e-9)           # taper: nothing above 3 km changes


def test_lblrtm_user_profile_matches_engine_water_column():
    """ppmv handed to LBLRTM integrates to the engine's water column over the same layer (within the
    interpolation error of the coarser LBLRTM level list)."""
    c = next(c for c in SETS["val_perturbed"] if c["kind"] == "horizontal")
    up = C.lblrtm_profile(c)
    p = C.profile_for(c)
    z = np.linspace(0, 12, 4001)
    _, T, rw, _ = p.at(z)
    col_engine = np.trapezoid(rw, z)
    _, T2, _, _ = p.at(up["z_km"])
    rw2 = up["h2o_ppmv"] * 1e-6 * up["p_hpa"] * 100 * C.atm.MW_H2O / (C.atm.R_UNIV * T2)
    m = up["z_km"] <= 12
    col_lbl = np.trapezoid(rw2[m], up["z_km"][m])
    assert col_lbl == pytest.approx(col_engine, rel=0.03)
    assert np.all(np.diff(up["z_km"]) > 0) and up["z_km"][0] == 0.0 and len(up["z_km"]) < 100


def test_lblrtm_args_follow_the_case():
    h = next(c for c in SETS["train"] if c["kind"] == "horizontal")
    a = C.lblrtm_args(h)
    assert a["itype"] == 1 and a["rng"] == h["rng"] and a["h1"] == h["h1"]
    air = next(c for c in SETS["train"] if c["kind"] == "air")
    a = C.lblrtm_args(air)
    assert a["itype"] == 2 and a["h2"] == air["h2"] and a["rng"] == air["rng"] and a["dep"] == 0.0
    assert C.lblrtm_profile(h) is None
