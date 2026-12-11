"""Statistics of the LBLRTM validation (src/irsense/validation.py), against references built by hand.

The reference here is synthetic: the shipped band model evaluated on chosen geometries, plus a known
offset. So every number below can be written down without running LBLRTM.
"""
import numpy as np
import pytest

from irsense import atmosphere as atm
from irsense import validation as V

NAMES = list(atm.MODEL_IDS)
CASES = [("horizontal", 3.0, 0.0, 0.0, 10.0), ("horizontal", 8.0, 0.0, 0.0, 40.0),
         ("down", 4.0, 0.0, 15.0, 0.0), ("down", 9.0, 0.0, 30.0, 0.0)]


def make_ref(offsets, models=(5, 5, 5, 5), perturb=(None,) * 4, splits=("val",) * 4):
    mdl = atm.MolecularBandModel()
    sel = np.arange(0, len(mdl.nu), 2)                        # a subset of the model's bins
    rows = []
    for (kind, h1, h2, dep, rng), m, pt in zip(CASES, models, perturb):
        dT0, rh0 = pt if pt else (None, None)
        prof = V.case_profile(NAMES[m], dT0, rh0)
        rows.append(mdl.transmittance(atm.path_amounts(prof, V.case_geometry(kind, h1, h2, dep, rng)))[-1][sel])
    T = np.array(rows) + np.asarray(offsets)[:, None]
    return dict(nu=np.asarray(mdl.nu)[sel], T_ref=T.astype("f8"), model=np.array(models),
                kind=np.array([c[0] for c in CASES]), h1=np.array([c[1] for c in CASES]),
                h2=np.array([c[2] for c in CASES]), dep=np.array([c[3] for c in CASES]),
                rng=np.array([c[4] for c in CASES]),
                dT0=np.array([np.nan if p is None else p[0] for p in perturb]),
                rh0=np.array([np.nan if p is None else p[1] for p in perturb]),
                split=np.array(splits), model_names=np.array(NAMES))


def test_exact_reference_gives_zero_error_everywhere():
    out = V.evaluate_lblrtm(make_ref([0, 0, 0, 0]))
    assert out["rms_per_bin"] == pytest.approx(0, abs=1e-12)
    assert out["bands"] and all(b["rms"] < 1e-12 and b["meets_target"] for b in out["bands"].values())


def test_constant_offset_is_bias_and_rms_and_sets_target_flag():
    out = V.evaluate_lblrtm(make_ref([0.01] * 4))                 # reference higher than model by 0.01
    b = out["bands"]["LWIR 8-12 um"]
    assert b["bias"] == pytest.approx(-0.01, abs=1e-12) and b["rms"] == pytest.approx(0.01, abs=1e-12)
    assert b["max_abs"] == pytest.approx(0.01, abs=1e-12) and b["meets_target"]
    bad = V.evaluate_lblrtm(make_ref([0.05] * 4))["bands"]["LWIR 8-12 um"]
    assert bad["rms"] == pytest.approx(0.05) and not bad["meets_target"] and bad["target"] == 0.03


def test_breakdown_by_kind_split_and_atmosphere():
    ref = make_ref([0.0, 0.0, 0.04, 0.04], models=(5, 5, 0, 0), splits=("val", "val", "val_long", "val_long"))
    b = V.evaluate_lblrtm(ref)["bands"]["MWIR 3-5 um"]
    assert b["by_kind"]["horizontal"] == pytest.approx(0, abs=1e-12)
    assert b["by_kind"]["down"] == pytest.approx(0.04)
    assert b["rms"] == pytest.approx(0.04 / np.sqrt(2))           # two clean, two off by 0.04
    assert b["by_split"]["val_long"]["rms"] == pytest.approx(0.04) and b["by_split"]["val"]["n"] == 2
    assert b["by_atmosphere"][NAMES[0]] == pytest.approx(0.04) and b["by_atmosphere"][NAMES[5]] == pytest.approx(0, abs=1e-12)


def test_perturbed_atmosphere_is_used_when_stated():
    pert = (None, None, (8.0, 0.3), None)
    ref = make_ref([0, 0, 0, 0], perturb=pert)
    assert V.evaluate_lblrtm(ref)["bands"]["LWIR 8-12 um"]["rms"] < 1e-12
    ref["dT0"][2], ref["rh0"][2] = np.nan, np.nan                 # now the model sees the plain atmosphere
    assert V.evaluate_lblrtm(ref)["bands"]["LWIR 8-12 um"]["rms"] > 1e-4


def test_reference_bins_must_lie_on_the_model_grid():
    ref = make_ref([0] * 4)
    ref["nu"] = ref["nu"] + 7.0
    with pytest.raises(ValueError):
        V.evaluate_lblrtm(ref)


def test_missing_reference_file_is_reported(tmp_path):
    assert V.load_lblrtm_reference(tmp_path / "nope.npz") is None


def test_shipped_reference_file_carries_the_aer_notice():
    ref = V.load_lblrtm_reference()
    if ref is None:
        pytest.skip("reference file not generated yet")
    text = str(ref["notice"])
    assert "Atmospheric and Environmental Research" in text and "redistributed" in text
    assert not set(np.unique(ref["split"])) & {"train"}
