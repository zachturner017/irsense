import pytest

from irsense import cache


@pytest.fixture
def fresh_caches():
    """Start from empty stage caches (tests that count hits or time cold stages)."""
    cache.clear_all()
    yield
    cache.clear_all()


import numpy as np  # noqa: E402
import pytest  # noqa: E402


def make_fake_ref(rms_offset_swir=0.0):
    """Reference = the shipped model on three paths, so the model matches it exactly (offset 0)."""
    from irsense import atmosphere as atm
    from irsense import validation as V
    names = list(atm.MODEL_IDS)
    mdl = atm.MolecularBandModel()
    specs = [("horizontal", 2.0, 0.0, 0.0, 150.0), ("down", 12.0, 0.0, 6.0, 0.0), ("air", 14.0, 9.0, 0.0, 120.0)]
    T = np.array([mdl.transmittance(atm.path_amounts(V.case_profile(names[5], None, None),
                                                    V.case_geometry(*sp)))[-1] for sp in specs])
    lam = 1e4 / np.asarray(mdl.nu)
    T[:, (lam > 3.7) & (lam < 4.2)] += rms_offset_swir          # push the 3.7-4.2 um window off by an offset
    return dict(nu=np.asarray(mdl.nu), T_ref=T, model=np.full(3, 5), kind=np.array([s[0] for s in specs]),
                h1=np.array([s[1] for s in specs]), h2=np.array([s[2] for s in specs]),
                dep=np.array([s[3] for s in specs]), rng=np.array([s[4] for s in specs]),
                dT0=np.full(3, np.nan), rh0=np.full(3, np.nan), split=np.array(["val"] * 3),
                model_names=np.array(names))




@pytest.fixture
def fake_ref():
    return make_fake_ref
