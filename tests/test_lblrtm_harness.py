"""Tests for scripts/lblrtm/lblio.py (Phase 4 reference harness).

The first group needs no AER software. The second needs a local LBLRTM/LNFL build and is skipped
without LBLRTM_EXE, LNFL_EXE, LBLRTM_NC and LNFL_TAPE3 (see scripts/lblrtm/lblio.py).
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts" / "lblrtm"))
import lblio  # noqa: E402


def _write_tape12(path, panels):
    """Minimal file in LBLRTM's layout: header record, then (v1, v2, ..) record + data record per panel."""
    def rec(b):
        return struct.pack("<i", len(b)) + b + struct.pack("<i", len(b))
    out = rec(b" " * 1416)
    for v1, v2, tau in panels:
        out += rec(struct.pack("<ddfi", v1, v2, 0.0, len(tau)) + b"\0" * 8)
        out += rec(np.asarray(tau, "<f8").tobytes())
    Path(path).write_bytes(out)


def test_read_tape12_roundtrip(tmp_path):
    a, b = np.linspace(0.1, 2.0, 50), np.linspace(2.0, 0.3, 50)
    _write_tape12(tmp_path / "T", [(1000.0, 1010.0, a), (1010.0, 1020.0, b)])
    nu, tau = lblio.read_tape12(tmp_path / "T")
    assert len(nu) == 100 and nu[0] == 1000.0 and nu[-1] == 1020.0
    np.testing.assert_array_equal(tau, np.concatenate([a, b]))


def test_bin_mean_of_constant_optical_depth_is_exp_minus_tau():
    nu = np.linspace(700.0, 800.0, 2001)
    T = lblio.bin_mean_T(nu, np.full_like(nu, 0.7), np.array([710.0, 730.0, 790.0]))
    np.testing.assert_allclose(T, np.exp(-0.7), rtol=1e-12)


def test_bin_mean_is_mean_of_transmittance_not_of_optical_depth():
    # half the bin opaque, half clear: mean T = 0.5, whereas exp(-mean tau) would be ~0
    nu = np.arange(700.0, 720.0, 0.01)
    tau = np.where(nu < 710.0, 1e3, 0.0)
    assert lblio.bin_mean_T(nu, tau, np.array([710.0]))[0] == pytest.approx(0.5, abs=1e-3)


def test_bin_with_no_samples_is_nan():
    assert np.isnan(lblio.bin_mean_T(np.array([700.0, 701.0]), np.zeros(2), np.array([900.0]))[0])


def test_tape5_horizontal_and_slant_records():
    h = lblio.tape5(5, 1, 3.0, 0.0, 10.0, 2000.0, 3000.0).splitlines()
    assert h[2] == "  2000.000  3000.000"
    assert h[3] == "    6    1    0    1    0    7    0"          # MODEL 6 = US standard, ITYPE 1
    assert h[4] == f"{3.0:10.3f}{'':20}{10.0:10.3f}"             # H1 in cols 1-10, RANGEF in 31-40
    s = lblio.tape5(0, 2, 4.0, 15.0, 0.0, 2000.0, 3000.0).splitlines()
    assert s[3].startswith("    1    2") and s[4] == f"{4.0:10.3f}{0.0:10.3f}{105.0:10.3f}"
    u = lblio.tape5(0, 3, 4.0, 15.0, 0.0, 2000.0, 3000.0).splitlines()
    assert u[4].endswith(f"{75.0:10.3f}")                        # zenith 90 - elevation
    with pytest.raises(ValueError):
        lblio.tape5(0, 4, 1.0, 0.0, 1.0, 1.0, 2.0)


_have = all(os.environ.get(k) for k in ("LBLRTM_EXE", "LNFL_EXE", "LBLRTM_NC", "LNFL_TAPE3"))
needs_lbl = pytest.mark.skipif(not _have, reason="local LBLRTM/LNFL build not configured")


@needs_lbl
def test_horizontal_optical_depth_is_additive_in_range():
    n1, t1, _ = lblio.run(5, 1, 3.0, 0.0, 4.0, 2400.0, 2440.0)
    n2, t2, _ = lblio.run(5, 1, 3.0, 0.0, 6.0, 2400.0, 2440.0)
    n3, t3, _ = lblio.run(5, 1, 3.0, 0.0, 10.0, 2400.0, 2440.0)
    assert len(n1) == len(n3) == len(n2)
    np.testing.assert_allclose(t1 + t2, t3, rtol=2e-3, atol=1e-6)


@needs_lbl
def test_vanishing_path_is_transparent():
    nu, tau, _ = lblio.run(5, 1, 3.0, 0.0, 1e-3, 2600.0, 2700.0)
    assert np.exp(-tau).min() > 1 - 1e-3          # a 1 m path: tau <= 3e-4 even at line cores


@needs_lbl
def test_single_co_line_integrates_to_strength_times_column(tmp_path):
    """Hand-computable: area of tau(nu) over one isolated line = S(T) * N (no dependence on width).

    One CO line at 2150 cm^-1, S(296 K) = 1e-19 cm^-1/(mol cm^-2), E'' = 0.  At T = 288.15 K the
    partition-function ratio Q(296)/Q(T) = 296/T to well under 1 % for a diatomic, and the
    stimulated-emission factor is 1 to 1e-4 here.  The column N is read back from LBLRTM's own log.
    The background (continuum) is removed by differencing against a run with the same line at S = 1e-40.
    """
    import re
    areas = []
    for S in (1.0e-19, 1.0e-40):
        d = tmp_path / f"S{S:g}"
        d.mkdir()
        (d / "line.par").write_text(
            f" 51{2150.0:12.6f}{S:10.3E}{1.0e-1:10.3E}.0500.4000{0.0:10.4f}0.70{0.0:8.6f}"
            "  0  0    0 0 0          0 0 0  5\n")
        mol = "".join("1" if i == 4 else "0" for i in range(47))
        (d / "TAPE5").write_text(f"one CO line\n{2100.0:10.3f}{2200.0:10.3f}\n{mol}    \n" + "%" * 55 + "\n")
        os.symlink("line.par", d / "TAPE1")
        subprocess.run([os.environ["LNFL_EXE"]], cwd=d, capture_output=True, check=True)
        os.environ["LNFL_TAPE3"], keep = str(d / "TAPE3"), os.environ["LNFL_TAPE3"]
        try:
            nu, tau, _ = lblio.run(5, 1, 0.0, 0.0, 10.0, 2100.0, 2200.0, workdir=d / "lbl", keep=True)
        finally:
            os.environ["LNFL_TAPE3"] = keep
        areas.append((nu, tau, (d / "lbl" / "TAPE6").read_bytes().decode("latin1")))
    (nu, t_line, log), (_, t_null, _) = areas
    N = float(re.search(r"AMOUNTS \(MOL CM-2\):.*?\n\s*\n\s*\n\s*((?:\S+\s+){4})(\S+)", log, re.S).group(2))
    area = np.trapezoid(t_line - t_null, nu)
    expected = 1.0e-19 * (296.0 / 288.15) * N
    assert area == pytest.approx(expected, rel=0.01)       # measured ratio 0.998 (Lorentz wings cut at 25 cm^-1)


@needs_lbl
@pytest.mark.parametrize("model", [0, 5])
def test_user_profile_reproduces_builtin_atmosphere_and_air_to_air_path(model):
    """MODEL 0 + the repo's AFGL arrays must agree with LBLRTM's built-in model to < 1e-3 in band T."""
    d = np.load(Path(__file__).parents[1] / "src/irsense/data/afgl_profiles.npz")
    prof = dict(z_km=d["alt_km"], p_hpa=d["p_hpa"][model], t_k=d["t_k"][model],
                h2o_ppmv=d["h2o_ppmv"][model], o3_ppmv=d["o3_ppmv"][model])
    c = np.arange(2410.0, 2790.0, 20.0)
    for args in ((1, 3.0, 0.0, 10.0, 0.0), (2, 12.0, 0.0, 60.0, 8.0)):     # horizontal; air-to-air 12 -> 8 km
        it, h1, dep, rng, h2 = args
        a, _ = lblio.run_bins(model, it, h1, dep, rng, c, h2=h2)
        b, _ = lblio.run_bins(model, it, h1, dep, rng, c, h2=h2, profile=prof)
        assert np.max(np.abs(a - b)) < 1e-3
