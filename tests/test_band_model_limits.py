"""Hand-computable checks of the molecular band model's building blocks (Phase 4, step 7).

Each expected value below follows from the formula in the docstring of the function under test, not
from running the model: Goody random band, weak- and strong-line limits, monotonicity, and the 20 cm^-1
averaging of an isolated Lorentz line.
"""
import sys
from pathlib import Path

import numpy as np
import pytest

from irsense import atmosphere as atm

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts" / "lblrtm"))
import lblio  # noqa: E402

G = atm.goody


def test_goody_weak_line_limit_is_optical_depth_equal_to_amount():
    # tau = x / sqrt(1 + x/g) -> x - x^2/(2 g) for x << g
    x, g = 1e-6, 1.0
    assert G(x, g) == pytest.approx(x * (1 - x / (2 * g)), rel=1e-12)
    assert G(0.0, g) == 0.0


def test_goody_strong_line_limit_is_square_root_law():
    # x >> g: tau -> sqrt(x g) (relative error ~ sqrt(g/x))/..: at x/g = 1e8, tau/sqrt(xg) = 1/sqrt(1 + g/x)
    x, g = 1e8, 1.0
    assert G(x, g) == pytest.approx(np.sqrt(x * g), rel=1e-8)


def test_goody_closed_form_at_equal_amount_and_overlap():
    g = 0.37
    assert G(g, g) == pytest.approx(g / np.sqrt(2.0), rel=1e-14)


def test_goody_is_monotone_bounded_and_nonnegative():
    x = np.geomspace(1e-9, 1e9, 400)
    for g in (1e-3, 0.1, 10.0):
        t = G(x, g)
        assert np.all(np.diff(t) >= 0) and np.all(t >= 0) and np.all(t <= x * (1 + 1e-12))
    assert np.all(np.diff(G(1.0, np.geomspace(1e-6, 1e6, 100))) >= 0)       # more overlap -> more absorption


def test_transmittance_never_increases_along_a_path_and_is_one_at_the_sensor():
    prof = atm.Profile.from_afgl("midlatitude_summer")
    for g in (atm.make_path(3.0, 0.0, 60.0, constant_altitude=True), atm.make_path(8.0, 12.0, 25.0)):
        T = atm.MolecularBandModel().transmittance(atm.path_amounts(prof, g))
        assert np.all(T[0] == 1.0)
        assert np.all(np.diff(T, axis=0) <= 1e-12) and T.min() >= 0.0 and T.max() <= 1.0


def test_fitted_parameters_are_finite_and_non_negative():
    p = atm._band_params()
    for k in ("ka", "ga", "kw", "gw", "cw", "cn", "co"):
        assert np.all(np.isfinite(p[k])) and np.all(p[k] >= 0), k
    assert np.all(np.diff(p["nu"]) > 0) and np.allclose(np.diff(p["nu"]), 20.0)


def test_twenty_wavenumber_average_of_an_isolated_lorentz_line():
    """Weak isolated line: mean T over the bin = 1 - (S N / width) * (2/pi) atan(half_width / gamma)  + O(tau^2).

    S N = 1e-3 cm^-1 and gamma = 0.05 cm^-1 give a peak tau of 6.4e-3, so the second-order term is ~1e-6.
    """
    SN, gam, w = 1e-3, 0.05, 20.0
    nu = np.arange(990.0, 1010.0 + 1e-9, 0.002)
    tau = SN * gam / np.pi / ((nu - 1000.0) ** 2 + gam ** 2)
    got = lblio.bin_mean_T(nu, tau, np.array([1000.0]), width=w)[0]
    want = 1.0 - SN / w * (2.0 / np.pi) * np.arctan((w / 2) / gam)
    assert got == pytest.approx(want, abs=5e-6)
