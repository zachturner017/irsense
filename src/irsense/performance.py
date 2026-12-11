"""Scenario evaluation: atmosphere + scene + sensor -> radiometric responsivity, SNR, Pd vs range."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import norm

from . import atmosphere as atm
from . import propagation as pp
from . import scene as sc
from .config import Config
from .detector import Detector
from .optics import Optics
from .radiometry import (SpectralGrid, dL_dT_band, earth_sun_factor, make_grid, planck_nu,
                         solar_exo_irradiance_nu, planck_photon_nu)
from .sensor import peak_pixel_fraction, ttp_probability

SKY_ELEV_TABLE = np.array([2.0, 5.0, 10.0, 20.0, 40.0, 90.0])


def detection_threshold(cfg: Config) -> float:
    """Gaussian threshold (in sigma) for the requested per-pixel Pfa; two-sided when polarity is 'both'."""
    pfa = cfg.processing.pfa_per_pixel
    return float(norm.isf(pfa / 2.0 if cfg.processing.detect_polarity == "both" else pfa))


def effective_snr(cfg: Config, snr):
    pol = cfg.processing.detect_polarity
    return np.abs(snr) if pol == "both" else (snr if pol == "hot" else -snr)


@dataclass
class Results:
    name: str
    cfg: Config
    range_km: np.ndarray
    data: dict
    fom: dict
    meta: dict

    def __getitem__(self, k):
        return self.data[k]


class Scenario:
    """Builds the environment once; evaluates sensor performance for any range vector."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        for name, d in cfg.scene.materials.items():
            d = dict(d); csv = d.pop("csv")
            sc.MATERIALS[name] = sc.load_material_csv(csv, name, **d)
        a, p, s, site = cfg.atmosphere, cfg.platform, cfg.scene, cfg.site
        lo = max(710.0, 1e4 / (cfg.band.lambda_max_um + 0.4)); hi = min(5010.0, 1e4 / (cfg.band.lambda_min_um - 0.3))
        self.grid = make_grid(np.floor(lo / 5) * 5, np.ceil(hi / 5) * 5, 5.0)
        self.hour = site.local_hour
        self.weather = sc.Weather(a.air_temp_c, a.air_temp_swing_k, a.rh_pct, a.pressure_hpa, a.wind_ms,
                                  a.cloud_cover, a.cloud_base_m / 1000.0, a.wet_surface or a.rain_rate_mm_hr > 0)
        self.p0 = a.pressure_hpa or atm.std_pressure_hpa(p.ground_elevation_m)
        self.T_air = self.weather.air_temp_k(self.hour)
        self.profile = atm.Profile.from_afgl(a.model, T0_k=self.T_air, rh0=self.weather.rh_at(self.hour),
                                             p0_hpa=self.p0, bl_height_km=a.bl_height_m / 1000.0)
        clouds = [pp.CloudLayer(c["base_m"] / 1000, c["top_m"] / 1000, c.get("ext_km1", 45.0)) for c in a.cloud_layers]
        self.hydro = pp.Hydrometeors(
            visibility_km=a.visibility_km, aerosol_scale_height_km=a.aerosol_scale_height_m / 1000.0,
            fog_visibility_km=a.fog_visibility_km, fog_depth_km=a.fog_depth_m / 1000.0,
            rain_rate_mm_hr=a.rain_rate_mm_hr, rain_top_km=a.rain_top_m / 1000.0, cloud_layers=clouds,
            solar_path_scatter=a.solar_path_scatter)
        self.optics = Optics(cfg.optics, cfg.detector.pitch_um)
        self.det = Detector(self.grid, cfg.band, cfg.detector, cfg.optics, self.optics)
        self._thermal()
        self._illumination()
        lam = self.grid.lam_um
        w = self.det.S * planck_photon_nu(self.grid.nu, 300.0)
        cdf = np.cumsum(w[::-1])[::-1]; cdf = (cdf.max() - cdf) / max(cdf.max(), 1e-30)
        order = np.argsort(lam)
        cw = np.cumsum(w[order]) / w.sum()
        qs = (np.arange(5) + 0.5) / 5
        self.lam_s = np.array([lam[order][np.searchsorted(cw, q)] for q in qs])
        self.lam_w = np.full(5, 0.2)

    # ------------------------------------------------------------------ thermal state
    def _thermal(self):
        c = self.cfg
        s, site = c.scene, c.site
        self.bg = sc.MATERIALS[s.background]
        self.tg = sc.MATERIALS[s.target.material]
        self.bg_diurnal = sc.diurnal_surface_temperature(self.bg, self.weather, site.lat_deg, site.day_of_year, self.p0)
        self.T_bg = self.bg_diurnal.T_at(self.hour)
        tt = s.target
        if tt.temperature_mode == "delta_t":
            self.T_tg = self.T_bg + tt.delta_t_k
            self.tg_diurnal = None
        elif tt.temperature_mode == "absolute":
            self.T_tg = tt.temperature_c + 273.15
            self.tg_diurnal = None
        else:
            self.tg_diurnal = sc.diurnal_target_temperature(
                self.tg, sc.TargetThermal(tt.skin_heat_capacity_j_m2k, tt.internal_heat_w_m2),
                self.weather, site.lat_deg, site.day_of_year, self.p0)
            self.T_tg = self.tg_diurnal.T_at(self.hour)

    # ------------------------------------------------------------------ illumination
    def _illumination(self):
        c, g = self.cfg, self.grid
        el, az = sc.sun_position(c.site.lat_deg, c.site.day_of_year, self.hour)
        self.sun_el, self.sun_az = el, az
        clear = pp.Hydrometeors(**{**self.hydro.__dict__, "cloud_layers": [], "rain_rate_mm_hr": 0.0, "fog_visibility_km": None})
        Cc = c.atmosphere.cloud_cover
        diffus_el = 36.87                                          # secant 5/3 diffusivity
        L_clear = pp.sky_radiance(self.profile, clear, g, diffus_el)
        if Cc > 0:
            cl = pp.Hydrometeors(**{**clear.__dict__, "cloud_layers": [pp.CloudLayer(
                c.atmosphere.cloud_base_m / 1000, c.atmosphere.cloud_base_m / 1000 + 0.5)]})
            L_over = pp.sky_radiance(self.profile, cl, g, diffus_el)
        else:
            L_over = L_clear
        self.E_sky = np.pi * ((1 - Cc) * L_clear + Cc * L_over)
        self.sky_table = []
        for e in SKY_ELEV_TABLE:
            Lc = pp.sky_radiance(self.profile, clear, g, e)
            Lo = pp.sky_radiance(self.profile, cl, g, e) if Cc > 0 else Lc
            self.sky_table.append((1 - Cc) * Lc + Cc * Lo)
        self.sky_table = np.array(self.sky_table)
        if el > 1.0:
            T_sun = pp.slant_transmittance_to_space(self.profile, clear, g, el)
            E0 = solar_exo_irradiance_nu(g.nu, earth_sun_factor(c.site.day_of_year))
            self.E_sun_norm = E0 * T_sun * sc.cloud_solar_factor(Cc)
            self.E_sun_horiz = self.E_sun_norm * np.sin(np.radians(el))
        else:
            self.E_sun_norm = np.zeros_like(g.nu); self.E_sun_horiz = np.zeros_like(g.nu)

    def _illum_at(self, depression_deg):
        L_m = np.array([np.interp(depression_deg, SKY_ELEV_TABLE, self.sky_table[:, j]) for j in range(self.grid.nu.size)])
        return sc.Illumination(self.sun_el, self.sun_az, self.E_sun_horiz, self.E_sky, L_m)

    def _scatter_cos(self, dep_deg):
        el, az = np.radians(self.sun_el), np.radians(self.sun_az)
        s = np.array([np.cos(el) * np.sin(az), np.cos(el) * np.cos(az), np.sin(el)])      # E,N,U
        a = np.radians(self.cfg.platform.los_azimuth_deg); d = np.radians(dep_deg)
        v = np.array([np.cos(d) * np.sin(a), np.cos(d) * np.cos(a), -np.sin(d)])
        return float(np.dot(s, v))

    # ------------------------------------------------------------------ paths
    def _path_for(self, R_km: float):
        p = self.cfg.platform
        h_s = p.altitude_agl_m / 1000.0
        h_t = 0.5 * self.cfg.scene.target.height_m / 1000.0
        dep = float(atm.depression_for_range(h_s, h_t, R_km)) if p.mode == "fixed_altitude" else p.depression_deg
        if p.mode == "fixed_depression":
            h_s_eff = h_s
        else:
            h_s_eff = h_s
        geom = atm.make_path(h_s_eff, dep, R_km)
        return geom, dep

    def target_geometry(self, dep_deg: float, R_km: float):
        t = self.cfg.scene.target
        d = np.radians(dep_deg)
        w = t.width_m / (R_km * 1e3)
        h = (t.length_m * np.sin(d) + t.height_m * np.cos(d)) / (R_km * 1e3)
        return w, h, w * h * (R_km * 1e3) ** 2

    # ------------------------------------------------------------------ evaluation
    def evaluate(self, ranges_km=None) -> Results:
        cfg, g, det, opt = self.cfg, self.grid, self.det, self.optics
        if ranges_km is None:
            r = cfg.platform.ranges
            ranges_km = (np.geomspace if r.log else np.linspace)(r.start_km, r.stop_km, r.num)
        ranges = np.asarray(ranges_km, float)
        h_s = cfg.platform.altitude_agl_m / 1000.0
        keys = ["tau_band", "Lpath_band", "dL_app", "dT_app_K", "frac", "t_int_ms", "N_t", "N_b", "dN", "sigma",
                "snr", "pd", "resp_e_K", "resp_dl_K", "sigma_shot", "sigma_dark", "sigma_read", "sigma_quant",
                "sigma_fpn", "ttp_n", "ttp_p", "depression_deg", "ifov_footprint_m", "pix_on_target", "r0_m",
                "well_fill", "snr_full"]
        out = {k: np.full(ranges.size, np.nan) for k in keys}
        kpfa = detection_threshold(cfg)
        thermal = cfg.detector.kind == "thermal"
        night = self.sun_el < 0
        fom = det.figures_of_merit()
        netd_ref = fom["NETD_mK"] * 1e-3 if thermal else None
        for i, R in enumerate(ranges):
            if cfg.platform.mode == "fixed_altitude" and R < h_s - 1e-6:
                continue
            geom, dep = self._path_for(R)
            sp_in = (self.E_sun_norm, self._scatter_cos(dep)) if self.sun_el > 1 else (None, None)
            ps = pp.integrate_path(self.profile, self.hydro, geom, g, E_sun_nu=sp_in[0], cos_theta_scatter=sp_in[1])
            tau, Lp = ps.tau_total[-1], ps.L_path[-1]
            ill = self._illum_at(dep)
            Lt = sc.surface_leaving_radiance(g, self.tg, self.T_tg, ill, dep)
            Lb = sc.surface_leaving_radiance(g, self.bg, self.T_bg, ill, dep)
            La_t, La_b = tau * Lt + Lp, tau * Lb + Lp
            band_w = det.S
            dLw = float(g.integrate(band_w * (La_t - La_b)))
            Lb_w = float(g.integrate(band_w * La_b))
            filt_norm = float(g.integrate(band_w))
            out["tau_band"][i] = float(g.integrate(band_w * tau * Lb) / max(g.integrate(band_w * Lb), 1e-30))
            out["Lpath_band"][i] = float(g.integrate(band_w * Lp)) / filt_norm
            out["dL_app"][i] = dLw / filt_norm
            out["depression_deg"][i] = dep
            dLdT = dL_dT_band(g, band_w / filt_norm, 300.0)
            out["dT_app_K"][i] = out["dL_app"][i] / dLdT
            # target sampling
            tw, th, area = self.target_geometry(dep, R)
            r0s = [pp.fried_parameter(geom, lam, cfg.atmosphere.cn2_surface, night) for lam in self.lam_s]
            out["r0_m"][i] = r0s[2]
            t_est = det.integration_time_s(float(det.rate_from_radiance(La_b))) if not thermal else 0.0
            def radial(nu):
                return opt.mtf_system(nu, self.lam_s, self.lam_w, r0_by_lam=r0s, t_int_s=0.0, pixel_active=1.0,
                                      include_pixel=False)
            smear = cfg.optics.los_rate_urad_s * 1e-6 * t_est
            F = peak_pixel_fraction(tw, th, opt.ifov, radial, smear_rad=smear,
                                    active_width=np.sqrt(cfg.detector.fill_factor), phase_mode=cfg.processing.phase_mode)
            out["frac"][i] = F
            out["ifov_footprint_m"][i] = opt.ifov * R * 1e3
            out["pix_on_target"][i] = area / (opt.ifov * R * 1e3) ** 2
            nfr = cfg.processing.frames_integrated
            if thermal:
                nedl = netd_ref * fom["dL_dT"]            # weighted-radiance noise equivalent
                sigma = nedl / np.sqrt(nfr)
                dN = F * dLw
                out["snr_full"][i] = dLw / sigma
                out["sigma"][i] = sigma; out["dN"][i] = dN
                snr = dN / sigma
                out["resp_e_K"][i] = F * fom["dL_dT"] * float(np.exp(-0))  # units: weighted radiance / K
            else:
                rt, rb = float(det.rate_from_radiance(La_t)), float(det.rate_from_radiance(La_b))
                t = det.integration_time_s(rb)
                out["t_int_ms"][i] = t * 1e3
                Nb, Nt = rb * t, rt * t
                dN = F * (Nt - Nb)
                nb = det.noise(Nb + F * (Nt - Nb), t, nfr)
                snr = dN / nb.total
                out["N_t"][i], out["N_b"][i], out["dN"][i], out["sigma"][i] = Nt, Nb, dN, nb.total
                out["sigma_shot"][i], out["sigma_dark"][i], out["sigma_read"][i] = nb.shot, nb.dark_shot, nb.read
                out["sigma_quant"][i], out["sigma_fpn"][i] = nb.quant, nb.fpn
                out["well_fill"][i] = nb.mean_e / cfg.detector.full_well_e
                out["snr_full"][i] = (Nt - Nb) / det.noise(Nt, t, nfr).total
                # end-to-end responsivity: apparent signal change per K of target temperature
                dT = 0.5
                Lt2 = sc.surface_leaving_radiance(g, self.tg, self.T_tg + dT, ill, dep)
                Lt1 = sc.surface_leaving_radiance(g, self.tg, self.T_tg - dT, ill, dep)
                rr = (float(det.rate_from_radiance(tau * Lt2 + Lp)) - float(det.rate_from_radiance(tau * Lt1 + Lp))) * t
                out["resp_e_K"][i] = F * rr
                out["resp_dl_K"][i] = F * rr / det.lsb_e
            out["snr"][i] = snr                                   # signed: + hotter than background
            out["pd"][i] = float(norm.sf(kpfa - effective_snr(cfg, snr)))
            if cfg.processing.ttp_enabled:
                def mtf_full(nu):
                    return opt.mtf_system(nu, self.lam_s, self.lam_w, r0_by_lam=r0s, t_int_s=t_est,
                                          pixel_active=np.sqrt(cfg.detector.fill_factor))
                n_res, ptask = ttp_probability(float(effective_snr(cfg, out["snr_full"][i])), mtf_full, opt.ifov, area, R,
                                               cfg.processing.task_v50, cfg.processing.ttp_snr_threshold,
                                               cfg.processing.ttp_xi_max_cyc_mrad)
                out["ttp_n"][i], out["ttp_p"][i] = n_res, ptask
        meta = dict(T_bg_K=self.T_bg, T_tg_K=self.T_tg, sun_el=self.sun_el, sun_az=self.sun_az, hour=self.hour,
                    T_air_K=self.T_air, band=cfg.band.name, thermal_kind=cfg.detector.kind)
        return Results(cfg.name, cfg, ranges, out, fom, meta)


    # ------------------------------------------------------------------ synthetic imagery
    def render_image(self, R_km: float, seed: int = 1):
        """Single-frame synthetic image (electrons) of the target at slant range ``R_km``."""
        cfg, g, det, opt = self.cfg, self.grid, self.det, self.optics
        geom, dep = self._path_for(R_km)
        sp_in = (self.E_sun_norm, self._scatter_cos(dep)) if self.sun_el > 1 else (None, None)
        ps = pp.integrate_path(self.profile, self.hydro, geom, g, E_sun_nu=sp_in[0], cos_theta_scatter=sp_in[1])
        tau, Lp = ps.tau_total[-1], ps.L_path[-1]
        ill = self._illum_at(dep)
        La_t = tau * sc.surface_leaving_radiance(g, self.tg, self.T_tg, ill, dep) + Lp
        La_b = tau * sc.surface_leaving_radiance(g, self.bg, self.T_bg, ill, dep) + Lp
        tw, th, area = self.target_geometry(dep, R_km)
        night = self.sun_el < 0
        r0s = [pp.fried_parameter(geom, lam, cfg.atmosphere.cn2_surface, night) for lam in self.lam_s]
        radial = lambda nu: opt.mtf_system(nu, self.lam_s, self.lam_w, r0_by_lam=r0s, t_int_s=0.0,
                                           pixel_active=1.0, include_pixel=False)
        F, field = peak_pixel_fraction(tw, th, opt.ifov, radial, active_width=np.sqrt(cfg.detector.fill_factor),
                                       phase_mode=cfg.processing.phase_mode, return_field=True)
        if field is None:                       # resolved target: draw a large rectangle
            n = 48
            field = np.zeros((n, n)); a0 = int(n * 0.25); field[a0:n - a0, a0:n - a0] = 1.0
        rng = np.random.default_rng(seed)
        if cfg.detector.kind == "thermal":
            Nb, Nt, sig = 0.0, float(g.integrate(det.S * (La_t - La_b))), 1.0
            img = Nb + np.clip(field, 0, 1) * Nt
            sigma = det.figures_of_merit()["NETD_mK"] * 1e-3 * det.figures_of_merit()["dL_dT"]
            img = img + rng.normal(0, sigma, img.shape); snr = F * Nt / sigma
        else:
            rt, rb = float(det.rate_from_radiance(La_t)), float(det.rate_from_radiance(La_b))
            t = det.integration_time_s(rb)
            Nb, Nt = rb * t, rt * t
            mean = Nb + np.clip(field, 0, 1) * (Nt - Nb)
            nb = det.noise(Nb, t)
            img = rng.poisson(np.maximum(mean + det.self_emission_rate() * t, 0)).astype(float) + \
                rng.normal(0, cfg.detector.read_noise_e, mean.shape) + rng.normal(0, nb.fpn, mean.shape)
            snr = F * (Nt - Nb) / det.noise(Nb + F * (Nt - Nb), t).total
        return img, dict(pix=area / (opt.ifov * R_km * 1e3) ** 2, snr=float(snr), frac=F)
