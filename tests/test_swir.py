"""Phase 5 (SWIR): solar spectrum, Rayleigh and phase functions, diffuse sky, night sky, dark current,
shortwave reflectance, and the SWIR presets end to end. Each physics piece is checked against a number
that can be computed by hand or against a published reference."""
import numpy as np
import pytest

from irsense import atmosphere as atm
from irsense import nightsky as ns
from irsense import propagation as pp
from irsense import scene as sc
from irsense.bands import BAND_PRESETS
from irsense.config import Config
from irsense.detector import dark_current_scale
from irsense.radiometry import SpectralGrid, earth_sun_factor, make_grid, solar_exo_irradiance_nu


# --------------------------------------------------------------------------- solar spectrum
def test_solar_total_is_the_solar_constant_and_band_energy_matches_the_table():
    g = make_grid(500.0, 36000.0, 5.0)
    total = np.trapezoid(solar_exo_irradiance_nu(g.nu), g.nu)
    assert total == pytest.approx(1361.0, abs=5.0)                       # solar constant, W m^-2
    d = np.load(atm.DATA_DIR / "solar_exo.npz")
    lam, E = d["lam_nm"], d["E_w_m2_nm"]
    m = (lam >= 900.0) & (lam <= 1700.0)
    want = np.trapezoid(E[m], lam[m])                                    # integral over wavelength, W m^-2
    gg = make_grid(1e4 / 1.7 * 1.0, 1e4 / 0.9, 2.0)
    got = np.trapezoid(solar_exo_irradiance_nu(gg.nu), gg.nu)            # integral over wavenumber
    assert got == pytest.approx(want, rel=0.003)


def test_solar_blackbody_tail_joins_the_table_without_a_step():
    nu = np.array([2490.0, 2499.0, 2501.0, 2510.0])                      # 4.016 .. 3.984 um, around the 4.0 um join
    E = solar_exo_irradiance_nu(nu)
    assert abs(E[1] / E[2] - 1.0) < 0.03 and abs(E[0] / E[3] - 1.0) < 0.1


def test_earth_sun_factor_scales_the_irradiance():
    nu = np.array([6000.0])
    assert solar_exo_irradiance_nu(nu, 1.034) == pytest.approx(solar_exo_irradiance_nu(nu) * 1.034)
    assert earth_sun_factor(3.0) == pytest.approx(1.033)                 # perihelion, 1 + 0.033 cos(0)


# --------------------------------------------------------------------------- Rayleigh and phase functions
def test_rayleigh_optical_depth_against_published_values():
    assert pp.rayleigh_tau_sea_level(0.55) == pytest.approx(0.0973, rel=0.005)     # Hansen & Travis / Teillet
    lam = np.array([0.55, 0.7, 0.9, 1.0, 1.25, 1.6])
    bodhaine = 0.0021520 * (1.0455996 - 341.29061 * lam ** -2 - 0.90230850 * lam ** 2) / \
        (1 + 0.0027059889 * lam ** -2 - 85.968563 * lam ** 2)             # Bodhaine et al. (1999) eq. 30
    assert np.max(np.abs(pp.rayleigh_tau_sea_level(lam) / bodhaine - 1)) < 0.015
    assert pp.rayleigh_tau_sea_level(0.9) / pp.rayleigh_tau_sea_level(1.8) == pytest.approx(16.0, rel=0.03)  # ~ lam^-4


def test_standard_atmosphere_column_and_vertical_rayleigh_depth():
    assert pp.RAYLEIGH_COLUMN_KM == pytest.approx(7.99, abs=0.02)        # p0 / (g m N_stp)
    nu = np.array([9500.0, 9510.0])
    grid = SpectralGrid(nu)
    prof = atm.Profile.from_afgl("us_standard_1976")
    geom = atm.make_path(0.0, -90.0, 100.0, max_ds_km=2.0, max_dz_km=0.1)
    clear = pp.Hydrometeors(visibility_km=1e9, free_trop_ext550_km1=0.0)
    ps = pp.integrate_path(prof, clear, geom, grid)
    tau_ray = -np.log(ps.tau_total[-1] / ps.tau_mol[-1])
    want = pp.rayleigh_tau_sea_level(1e4 / nu) * prof.at(np.array([0.0]))[0][0] / atm.P_STP
    assert np.allclose(tau_ray, want, rtol=0.02)


def test_phase_functions_are_normalised_and_azimuth_means_match_quadrature():
    mu = np.linspace(-1, 1, 20001)
    assert 2 * np.pi * np.trapezoid(pp.rayleigh_phase(mu), mu) == pytest.approx(1.0, abs=1e-6)
    assert 2 * np.pi * np.trapezoid(pp.hg_phase(mu, 0.7), mu) == pytest.approx(1.0, abs=2e-4)
    phi = (np.arange(4096) + 0.5) * 2 * np.pi / 4096
    ev, es = np.radians(25.0), np.radians(50.0)
    cos_t = np.sin(ev) * np.sin(es) + np.cos(ev) * np.cos(es) * np.cos(phi)
    assert pp.rayleigh_phase_azmean(25.0, 50.0) == pytest.approx(np.mean(pp.rayleigh_phase(cos_t)), rel=1e-9)
    assert pp.hg_phase_azmean(25.0, 50.0, 0.7) == pytest.approx(np.mean(pp.hg_phase(cos_t, 0.7)), rel=1e-4)


def test_downward_share_of_single_scattering():
    assert pp.hg_fraction_down(30.0, 0.0) == pytest.approx(0.5, abs=1e-4)           # isotropic: half
    assert pp.hg_fraction_down(60.0, 0.7) > pp.hg_fraction_down(20.0, 0.7) > 0.5   # forward scatter, steeper sun: more down


def test_rayleigh_only_diffuse_irradiance_is_half_the_scattered_beam():
    """Single scattering by a Rayleigh-only atmosphere sends exactly half of what the beam loses downward
    (the phase function is symmetric), so E_dif ~ 0.5 tau_R E_n when tau_R is small and absorption is nil."""
    prof = atm.Profile.from_afgl("us_standard_1976")
    clear = pp.Hydrometeors(visibility_km=1e9, free_trop_ext550_km1=0.0)
    nu = np.arange(9400.0, 9700.0, 10.0)
    grid = SpectralGrid(nu)
    E0 = np.full(nu.size, 1.0)
    for el in (30.0, 70.0):
        z, Eb = pp.solar_beam_profile(prof, clear, grid, el, E0)
        Edif = pp.sky_diffuse_solar(prof, clear, grid, el, (z, Eb))
        t_vert = pp.integrate_path(prof, clear, atm.make_path(0.0, -90.0, 100.0, max_ds_km=2.0, max_dz_km=0.1), grid).tau_mol[-1]
        ok = t_vert > 0.975                                               # the clearest bins (weak absorption stays)
        assert ok.sum() >= 5
        want = 0.5 * pp.rayleigh_tau_sea_level(1e4 / nu[ok]) * prof.at(np.array([0.0]))[0][0] / atm.P_STP
        # the beam and the scattered light lose a few % to weak absorption on the way, hence the margin
        assert np.allclose(Edif[ok] / E0[ok], want, rtol=0.12) and np.all(Edif[ok] / E0[ok] < want * 1.01)


def test_aerosol_adds_solar_path_radiance_and_zero_sun_adds_none():
    prof = atm.Profile.from_afgl("midlatitude_summer")
    grid = SpectralGrid(np.arange(6000.0, 7000.0, 20.0))
    geom = atm.make_path(1.0, 0.0, 5.0, constant_altitude=True)
    E = np.full(grid.nu.size, 0.1)
    z = (np.array([0.0, 60.0]), np.vstack([E, E]))
    kw = dict(E_sun_z=z, cos_theta_scatter=0.0)
    hazy = pp.integrate_path(prof, pp.Hydrometeors(visibility_km=5.0), geom, grid, **kw).L_path_scatter[-1]
    clean = pp.integrate_path(prof, pp.Hydrometeors(visibility_km=50.0), geom, grid, **kw).L_path_scatter[-1]
    none = pp.integrate_path(prof, pp.Hydrometeors(visibility_km=5.0), geom, grid).L_path_scatter[-1]
    assert hazy.mean() > clean.mean() > 0 and np.all(none == 0)


# --------------------------------------------------------------------------- night sky
def test_airglow_surface_brightness_to_radiance_by_hand():
    arcsec2 = (np.pi / (180 * 3600)) ** 2
    assert arcsec2 == pytest.approx(2.3504e-11, rel=1e-4) and ns.ARCSEC2_SR == pytest.approx(arcsec2)
    want = 3.129e-9 * 10 ** (-0.4 * 15.9) / arcsec2                      # J band, W m^-2 sr^-1 um^-1
    assert ns.mag_to_radiance_w_m2_sr_um("J") == pytest.approx(want) and want == pytest.approx(5.8e-5, rel=0.01)
    assert ns.airglow_radiance_um(np.array([1.25]))[0] == pytest.approx(want)


def test_airglow_wavenumber_density_conserves_the_band_energy():
    lam = np.linspace(1.0, 1.8, 4001)
    per_um = np.trapezoid(ns.airglow_radiance_um(lam), lam)
    nu = np.linspace(1e4 / 1.8, 1e4 / 1.0, 4001)
    per_cm = np.trapezoid(ns.airglow_radiance_nu(nu), nu)
    assert per_cm == pytest.approx(per_um, rel=2e-3)
    assert ns.airglow_radiance_nu(nu, 2.5).sum() == pytest.approx(2.5 * ns.airglow_radiance_nu(nu).sum())


def test_van_rhijn_and_moon_phase_closed_forms():
    assert ns.van_rhijn(90.0) == pytest.approx(1.0)
    r = 6371.0 / (6371.0 + 87.0)
    assert ns.van_rhijn(30.0) == pytest.approx(1.0 / np.sqrt(1 - r ** 2 * np.sin(np.radians(60.0)) ** 2))   # zenith angle 60 deg
    assert ns.moon_phase_factor(1.0) == pytest.approx(1.0)
    assert ns.moon_phase_factor(0.5) == pytest.approx(10 ** (-0.4 * (0.026 * 90 + 4e-9 * 90 ** 4)), rel=1e-9)   # a = 90 deg
    assert ns.moon_phase_factor(0.0) < 1e-3


# --------------------------------------------------------------------------- detector dark current
def test_dark_current_scaling_by_hand():
    from irsense.config import DetectorCfg
    d = DetectorCfg(temperature_k=87.0, dark_ref_temp_k=77.0, qe_cut_off_um=5.0)
    eg = 1.239841984 / 5.0
    want = (87.0 / 77.0) ** 3 * np.exp(eg / 8.617333262e-5 * (1 / 77.0 - 1 / 87.0))
    assert dark_current_scale(d) == pytest.approx(want)
    assert dark_current_scale(DetectorCfg(temperature_k=77.0, dark_ref_temp_k=77.0)) == 1.0
    assert dark_current_scale(DetectorCfg(kind="thermal", temperature_k=300.0)) == 1.0


def test_wider_gap_detectors_gain_more_dark_current_per_kelvin_in_relative_terms():
    """exp(-Eg/kT) is steeper for a larger gap: 10 K of warming multiplies a 5.3 um cut-off detector's dark
    current by more than a 12.4 um one's (the long-wave detector starts from a far larger value, though)."""
    from irsense.config import DetectorCfg
    mw = dark_current_scale(DetectorCfg(temperature_k=87.0, dark_ref_temp_k=77.0, qe_cut_off_um=5.3))
    lw = dark_current_scale(DetectorCfg(temperature_k=87.0, dark_ref_temp_k=77.0, qe_cut_off_um=12.4))
    assert mw > lw > 1.0
    assert mw == pytest.approx((87 / 77) ** 3 * np.exp(1.239841984 / 5.3 / 8.617333262e-5 * (1 / 77 - 1 / 87)))


# --------------------------------------------------------------------------- shortwave reflectance
def test_materials_cover_the_shortwave_and_are_consistent():
    assert "snow" in sc.MATERIALS
    lam = np.linspace(0.9, 14.0, 300)
    for name, m in sc.MATERIALS.items():
        eps = m.emissivity(lam)
        assert np.all((eps > 0) & (eps < 1.0 + 1e-9)), name
        assert m.lam_tab[0] == 0.9 and m.lam_tab[-1] == 14.0 and np.all(np.diff(m.lam_tab) > 0), name
    g = sc.MATERIALS["grass"]
    assert g.emissivity(np.array([1.4]))[0] > g.emissivity(np.array([1.25]))[0]              # water-vapour dip in reflectance
    assert sc.MATERIALS["water"].emissivity(np.array([1.6]))[0] > 0.99                        # water is black in the SWIR
    assert sc.MATERIALS["snow"].emissivity(np.array([1.6]))[0] > sc.MATERIALS["snow"].emissivity(np.array([1.0]))[0]


def test_lambertian_reflected_radiance_is_rho_e_over_pi():
    grid = SpectralGrid(np.array([8000.0]))                              # 1.25 um: thermal emission is nil
    m = sc.MATERIALS["concrete"]
    ill = sc.Illumination(60.0, 0.0, np.array([0.5]), np.array([0.1]), np.array([0.0]))
    L = sc.surface_leaving_radiance(grid, m, 300.0, ill, 20.0)
    rho = 1.0 - m.emissivity(np.array([1.25]))[0]
    assert L[0] == pytest.approx(rho * 0.6 / np.pi, rel=1e-6)


# --------------------------------------------------------------------------- the presets end to end
def _swir(extra=None, band="SWIR"):
    ov = {**BAND_PRESETS[band]["overrides"], "platform": {"ranges": {"start_km": 1.0, "stop_km": 30.0, "num": 6, "log": True}}}
    from irsense.guided import merge
    return Config().with_overrides(merge(ov, extra or {}))


def test_swir_presets_are_enabled_and_validate():
    for b in ("SWIR", "eSWIR"):
        assert BAND_PRESETS[b]["enabled"] is True
        _swir(band=b)


def test_swir_day_is_sunlight_limited_and_night_is_airglow_limited():
    from irsense import engine
    day = engine.evaluate(_swir())
    night = engine.evaluate(_swir({"site": {"local_hour": 2.0}}))
    ok = np.isfinite(day.data["snr"])
    assert np.nanmin(np.abs(day.data["snr"])) > 5.0 * np.nanmax(np.abs(night.data["snr"])[np.isfinite(night.data["snr"])])
    more = engine.evaluate(_swir({"site": {"local_hour": 2.0, "airglow_scale": 4.0}}))
    moon = engine.evaluate(_swir({"site": {"local_hour": 2.0, "moon_illuminated_fraction": 1.0, "moon_elevation_deg": 60.0}}))
    a, b, c = (np.abs(x.data["snr"][ok]) for x in (night, more, moon))
    assert np.all(b > a) and np.all(c > a)


def test_no_sunlight_term_at_night_and_sky_is_brighter_with_the_sun_up():
    from irsense import engine
    a_day = engine.atmos_stage(_swir())[0]
    a_night = engine.atmos_stage(_swir({"site": {"local_hour": 2.0}}))[0]
    assert np.all(a_night.E_sun_horiz == 0) and a_night.E_sun_z is None
    assert a_day.E_sky.mean() > 50.0 * a_night.E_sky.mean() > 0                      # skylight, not airglow


def test_dark_current_follows_detector_temperature_in_the_engine():
    from irsense import engine
    cold = engine.evaluate(_swir({"detector": {"temperature_k": 250.0}}, band="eSWIR"))
    warm = engine.evaluate(_swir({"detector": {"temperature_k": 290.0}}, band="eSWIR"))
    assert np.nanmax(np.abs(cold.data["snr"])) > 0 and not np.allclose(cold.data["snr"], warm.data["snr"], equal_nan=True)
