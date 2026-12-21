""""How this is computed" for every web-app plot: equations, the config keys that feed them, the
functions that compute them, and how far each part of the chain has been checked.

Pure data. ``tests/test_explain.py`` checks that every key is in the control schema and every
function reference imports, so the text cannot silently drift from the code.

Confidence tags (``CONFIDENCE``) say what has and has not been compared with an independent
reference. The only quantitative comparison in the repository is the molecular transmittance
against held-out LOWTRAN7 paths; its numbers are computed by :func:`irsense.validation.run_validation`
from the shipped data file and filled in by :func:`confidence`, never typed here.
"""
from __future__ import annotations

from functools import lru_cache

# --------------------------------------------------------------------------- confidence tags
CONFIDENCE = {
    "transmittance": dict(
        label="Transmittance: compared with {reference}",
        level="checked",
        text=("Molecular transmittance is a band model fitted to {fit_reference} and compared with {n_cases} "
              "held-out {reference} paths (geometries not used in the fit): band-mean rms error {mwir_rms:.3f} in 3–5 µm and "
              "{lwir_rms:.3f} in 8–12 µm, worst path {worst:.3f}. Aerosol, fog, rain and cloud extinction, path "
              "radiance and solar scattering are not part of that comparison."),
    ),
    "shortwave": dict(
        label="SWIR scene: approximate, not compared",
        level="unchecked",
        text=("Below 2.6 µm the signal is reflected light. Sunlight is single-scattered only (no multiple scattering), "
              "the built-in reflectance spectra are constructed from published spectral shapes rather than measured, "
              "and the night sky is a typical dark-site airglow spectrum with direct moonlight. None of these was "
              "compared with a reference code or measurement; the molecular transmittance is."),
    ),
    "radiometry": dict(
        label="Radiometry: unit-tested, not compared",
        level="unchecked",
        text=("Planck, photon conversion, path radiance and the electron chain are checked by unit tests "
              "(Stefan–Boltzmann, Wien, shot-noise limit, energy conservation) but have not been compared with "
              "a reference code or measurements."),
    ),
    "thermal": dict(
        label="Thermal state: not field-validated",
        level="unchecked",
        text=("Ground and target temperatures come from a 1-D surface energy balance with representative material "
              "properties. It has not been compared with measured temperatures; ±3–5 K is a realistic error, "
              "which moves Pd more than any other single input."),
    ),
    "clutter": dict(
        label="Clutter: off, or illustrative",
        level="unchecked",
        text=("By default the background is uniform and only Gaussian noise limits detection, so Pd is an upper "
              "bound for a real scene. With scene.clutter_rms_fraction above zero a parametric, power-law clutter "
              "field is added; its rms, correlation length and exponent are user inputs, not measured values, and "
              "the false-alarm threshold stays Gaussian although real clutter has heavier tails."),
    ),
    "optics": dict(
        label="Optics: textbook formulas",
        level="unchecked",
        text=("Diffraction, wavefront error (Shannon/Hopkins, valid to about 0.18 waves rms), jitter, smear, "
              "pixel and Fried turbulence MTFs are standard closed forms, unit-tested at their limits; not compared "
              "with a ray-trace or measured MTF."),
    ),
    "irst_attribution": dict(
        label="What changed (IRST): one-at-a-time split, not a measurement",
        level="unchecked",
        text=("The change in range at Pd 0.9 on the IRST page is split between source, transmission, background, blur, "
              "sensor, clutter and threshold by swapping one stage at a time between the old and new design "
              "(irst_attribution.py). The stage quantities reproduce the IRST evaluation exactly (tested), but the split "
              "itself is a first-order bookkeeping: stages interact because Pd is non-linear, and the remainder is shown as "
              "interaction. The blur and clutter-filtering fractions are held at each design's own integration time. A band "
              "change cannot be split, only its total shown. It inherits every assumption of the IRST page (grey-body "
              "source, Gaussian threshold, illustrative clutter)."),
    ),
    "readout": dict(
        label="Readout limit: a lower bound, off by default",
        level="unchecked",
        text=("With the IRST page's readout limit on, a frame takes at least rows read x columns / (outputs x pixel clock) "
              "to read (readout.py), with no row or frame overhead, so the frame rate it allows is an upper bound on a real "
              "circuit. Integrate-then-read leaves the frame period less the readout for integration; integrate-while-read "
              "leaves the whole period. A window reads fewer rows and narrows the field of view. Unit-tested at its limits, "
              "not compared with a device."),
    ),
    "uncooled": dict(
        label="Uncooled crystal (IRST): NETD only",
        level="unchecked",
        text=("An uncooled (thermal) detector on the IRST page is described by its NETD at F/1, scaled by (1 + 4F²)/5 and the "
              "optics' transmission, as on the imager page. Its signal is the point source's power spread over a pixel, in "
              "scene radiance. There is no well, dark current or shot noise, and no measured device behind the NETD."),
    ),
    "plume": dict(
        label="Breath plume (IRST): illustrative band shapes, off by default",
        level="unchecked",
        text=("With the IRST source's plume on, a hot-gas area adds emission in the CO₂ band near 4.3 µm and the H₂O band near "
              "2.7 µm (plume.py). Each band is a pair of Gaussian wings of chosen width and depth, widening as the square root "
              "of gas temperature, with emissivity 1 − exp(−depth). The shapes are illustrative, not line-by-line or measured: "
              "the air's absorption of the band centre over a long path is only as good as the 5 cm⁻¹ band model's."),
    ),
    "detection": dict(
        label="Detection: Gaussian threshold model",
        level="unchecked",
        text=("Pd is a single-pixel Gaussian threshold test against the stated Pfa; no tracker, no multi-frame "
              "logic; clutter only if enabled, and then as a Gaussian-equivalent term."),
    ),
}


@lru_cache(maxsize=1)
def validation_summary() -> dict:
    """Numbers from the held-out comparison (about a second; cached).

    LBLRTM when its reference file is installed (the model is then fitted to LBLRTM), else the Phase 0
    LOWTRAN7 comparison. ``missed`` lists bands whose rms is above the Phase 4 target (LBLRTM only).
    """
    from .validation import evaluate_lblrtm, load_lblrtm_reference, run_validation
    ref = load_lblrtm_reference()
    if ref is not None:
        v = evaluate_lblrtm(ref)
        b = v["bands"]
        return dict(reference="LBLRTM", fit_reference="LBLRTM", n_cases=v["n_cases"], rms_per_bin=v["rms_per_bin"],
                    bands=b, mwir_rms=b["MWIR 3-5 um"]["rms"], lwir_rms=b["LWIR 8-12 um"]["rms"],
                    worst=max(x["max_abs"] for x in b.values()),
                    missed=[k for k, x in b.items() if not x["meets_target"]])
    v = run_validation()
    b = v["bands"]
    return dict(reference="LOWTRAN7", fit_reference="LOWTRAN7", n_cases=v["n_cases"], rms_per_bin=v["rms_per_bin"],
                bands={k: dict(rms=x["rms"], max_abs=x["max_abs"], bias=x["bias"]) for k, x in b.items()},
                mwir_rms=b["MWIR 3-5 um"]["rms"], lwir_rms=b["LWIR 8-12 um"]["rms"],
                worst=max(x["max_abs"] for x in b.values()), missed=[])


def confidence() -> dict:
    """Confidence tags with the validation numbers filled in."""
    v = validation_summary()
    out = {}
    for k, t in CONFIDENCE.items():
        out[k] = dict(t, label=t["label"].format(**v), text=t["text"].format(**v))
        if k == "transmittance" and v["missed"]:
            out[k]["text"] += " Bands that miss their target: " + ", ".join(v["missed"]) + "."
    return out


# --------------------------------------------------------------------------- per-plot explainers
# Each equation: ``tex`` (KaTeX) and ``note`` (one sentence of plain English, symbols defined).
# ``keys``: config keys that feed the plot most directly (not every upstream key).
# ``functions``: dotted references to the code that computes it.
EXPLAINERS: dict[str, dict] = {
    "pd": dict(
        title="Detection probability and SNR vs range",
        summary=("At every range the model forms the brightest-pixel signal difference between target and "
                 "background, divides by the pixel noise, and turns that SNR into a probability of crossing a "
                 "threshold set by the false-alarm rate."),
        equations=[
            dict(tex=r"\mathrm{SNR}(R) = \frac{F(R)\,\left[N_t(R) - N_b(R)\right]}{\sigma(R)}",
                 note=("N_t and N_b are the electrons from a pixel filled by target or background; F is the fraction "
                       "of the brightest pixel the target fills after blur; σ is the total pixel noise (plot 6), including the filtered structured clutter when it is switched on.")),
            dict(tex=r"k = \Phi^{-1}\!\left(1 - \tfrac{P_{fa}}{2}\right)",
                 note=("k is the threshold in units of σ that gives the per-pixel false-alarm probability (P_fa in "
                       "place of P_fa/2 when only hot or only cold targets are sought).")),
            dict(tex=r"P_d = \Phi\!\left(|\mathrm{SNR}| - k\right)",
                 note="Φ is the standard normal cumulative distribution. With polarity hot or cold the sign of SNR counts."),
            dict(tex=r"R_{P} : \ln R \text{ interpolated where } P_d \text{ first falls below } P",
                 note="The headline ranges at Pd 0.5 and 0.9 interpolate between samples in log range."),
        ],
        keys=["processing.pfa_per_pixel", "processing.detect_polarity", "processing.frames_integrated",
              "platform.ranges.start_km", "platform.ranges.stop_km", "platform.ranges.num"],
        functions=["irsense.engine.sensor_stage", "irsense.engine.detection_threshold", "irsense.engine.effective_snr",
                   "irsense.engine.range_at_pd"],
        confidence=["detection", "transmittance", "thermal", "clutter"],
    ),
    "budget": dict(
        title="Radiometric budget (electrons)",
        summary=("Follows the target–background difference from the ground to the detector at the detail range: "
                 "surface contrast, losses in the atmosphere, the added path radiance, the optics and detector "
                 "conversion, and the share the brightest pixel keeps after blur."),
        equations=[
            dict(tex=r"L_{app}(\tilde\nu) = \tau(\tilde\nu)\,L_s(\tilde\nu) + L_{path}(\tilde\nu)",
                 note="Radiance at the aperture: surface radiance L_s attenuated by the path transmittance τ, plus path radiance."),
            dict(tex=r"\dot N = A_{pix}\,\Omega_{eff}\,\tau_{opt}\int \frac{L_{app}(\tilde\nu)}{h c \tilde\nu}\,S(\tilde\nu)\,d\tilde\nu",
                 note=("Photo-electron rate: pixel active area × projected solid angle × optics transmission × "
                       "photon radiance weighted by the spectral response S (QE × cold filter).")),
            dict(tex=r"\Omega_{eff} = \frac{\pi}{1 + 4F_\#^2}\,(1 - \varepsilon_{obs}^2)",
                 note="Solid angle of the f-number cone, reduced by the central obscuration ε_obs."),
            dict(tex=r"N = \dot N\,t_{int}, \qquad \Delta N = F\,(N_t - N_b)",
                 note="Electrons per frame; t_int is fixed or chosen to fill a set fraction of the well."),
        ],
        keys=["optics.aperture_diameter_m", "optics.focal_length_m", "optics.transmission", "optics.obscuration_ratio",
              "detector.pitch_um", "detector.fill_factor", "detector.qe_peak", "detector.integration_time_ms",
              "detector.auto_fill_fraction", "band.lambda_min_um", "band.lambda_max_um"],
        functions=["irsense.detector.Detector.rate_from_radiance", "irsense.detector.Detector.integration_time_s",
                   "irsense.optics.Optics.omega_eff", "irsense.sensor.peak_pixel_fraction", "irsense.engine.detail"],
        confidence=["radiometry", "transmittance", "shortwave", "thermal"],
    ),
    "spectra": dict(
        title="Spectral radiance and transmittance",
        summary=("Shows where in the band the signal lives: what the surfaces emit and reflect, what the "
                 "atmosphere passes, and what it adds on the way to the sensor."),
        equations=[
            dict(tex=r"\begin{aligned}L_s &= \varepsilon\,B(\tilde\nu, T) + (1 - f_s)\,\rho\,\frac{E_{sky} + E_{sun}}{\pi}\\ &\quad + f_s\,\rho_s\,L_{sky}\end{aligned}",
                 note=("Surface-leaving radiance: emission (emissivity ε, Planck B) plus diffuse and specular "
                       "reflection of sky and sun, with ρ = 1 − ε and specular share f_s.")),
            dict(tex=r"B(\tilde\nu, T) = \frac{2 h c^2 \tilde\nu^3}{e^{h c \tilde\nu / k T} - 1}",
                 note="Planck radiance per unit wavenumber ν̃."),
            dict(tex=r"\begin{aligned}\tau &= e^{-\tau_{mol}}\,e^{-\int \beta_{ext}\,ds}\\ \tau_{mol} &= \textstyle\sum \dfrac{x}{\sqrt{1 + x/\gamma}}\end{aligned}",
                 note=("Path transmittance: Goody random-band molecular depth (fitted to LBLRTM) times aerosol, fog, "
                       "rain and cloud extinction.")),
            dict(tex=r"\begin{aligned}L_{path} &= \int B(T(s))\,d\tau(s)\\ &\quad + \int \beta_{sca}\,p(\theta)\,E_{sun}\,\tau(s)\,ds\end{aligned}",
                 note="Path radiance: emission of every layer seen through the rest of the path, plus single-scattered sunlight."),
        ],
        keys=["band.lambda_min_um", "band.lambda_max_um", "band.edge_width_um", "atmosphere.model", "atmosphere.rh_pct",
              "atmosphere.visibility_km", "atmosphere.air_temp_c", "scene.target.material", "scene.background"],
        functions=["irsense.scene.surface_leaving_radiance", "irsense.radiometry.planck_nu",
                   "irsense.propagation.integrate_path", "irsense.atmosphere.MolecularBandModel.transmittance"],
        confidence=["transmittance", "radiometry", "shortwave", "thermal"],
    ),
    "diurnal": dict(
        title="Diurnal temperatures and thermal crossover",
        summary=("Ground and target temperatures over 24 hours. Where the target–background difference changes "
                 "sign (thermal crossover) the thermal contrast vanishes and detection relies on reflected light "
                 "and emissivity differences."),
        equations=[
            dict(tex=r"\rho c\,\frac{\partial T}{\partial t} = \frac{\partial}{\partial z}\left(k\,\frac{\partial T}{\partial z}\right)",
                 note="1-D heat conduction into the ground (27 nodes, about 2.6 m deep), backward Euler in time."),
            dict(tex=r"G = (1 - a)\,S + \varepsilon\,L_\downarrow - \varepsilon\sigma T_0^4 - H - LE",
                 note=("Surface energy balance: absorbed sunlight and sky longwave, minus emitted longwave, sensible "
                       "heat H and latent heat LE; G flows into the ground.")),
            dict(tex=r"\begin{aligned}C_{skin}\,\frac{dT_t}{dt} &= (1 - a)\,S + \varepsilon\,L_\downarrow\\ &\quad - \varepsilon\sigma T_t^4 - H + q_{int}\end{aligned}",
                 note="Target: a thin skin of heat capacity per area C_skin with optional internal heating q_int."),
            dict(tex=r"t_{\times} : T_t(t) - T_b(t) = 0",
                 note="Crossover times are the zero crossings of the difference curve."),
        ],
        keys=["site.lat_deg", "site.day_of_year", "site.local_hour", "atmosphere.air_temp_c",
              "atmosphere.air_temp_swing_k", "atmosphere.wind_ms", "atmosphere.cloud_cover",
              "scene.target.temperature_mode", "scene.target.delta_t_k", "scene.target.skin_heat_capacity_j_m2k",
              "scene.target.internal_heat_w_m2"],
        functions=["irsense.scene.diurnal_surface_temperature", "irsense.scene.diurnal_target_temperature",
                   "irsense.engine.diurnal"],
        confidence=["thermal"],
    ),
    "mtf": dict(
        title="MTF budget and ensquared energy",
        summary=("How sharply the sensor images a point: each blur source as a transfer function, multiplied "
                 "into the system MTF, and the share of a point source's energy that lands in one pixel."),
        equations=[
            dict(tex=r"\begin{aligned}\mathrm{MTF}_{sys} &= \textstyle\sum_\lambda w_\lambda\,\mathrm{MTF}_{diff}\,\mathrm{MTF}_{wfe}\,\mathrm{MTF}_{turb}"
                     r"\\ &\quad\times\mathrm{MTF}_{jit}\,\mathrm{MTF}_{smear}\,\mathrm{MTF}_{pix}\end{aligned}",
                 note="Wavelength-dependent terms are averaged over the band with signal weights w_λ."),
            dict(tex=r"\mathrm{MTF}_{diff} = \tfrac{2}{\pi}\left(\arccos s - s\sqrt{1 - s^2}\right),\quad s = \frac{\xi\lambda}{D}",
                 note="Circular aperture of diameter D (annular apertures use a numerical OTF)."),
            dict(tex=r"\mathrm{MTF}_{wfe} = 1 - \left(\tfrac{W}{0.18}\right)^2\left[1 - 4(s - 0.5)^2\right]",
                 note="Shannon/Hopkins rms wavefront error W in waves; valid up to about 0.18 waves."),
            dict(tex=r"\begin{aligned}\mathrm{MTF}_{jit} &= e^{-2(\pi\sigma_j\xi)^2}\\ \mathrm{MTF}_{smear} &= |\mathrm{sinc}(\xi\,\omega t_{int})|"
                     r"\\ \mathrm{MTF}_{pix} &= |\mathrm{sinc}(\xi\,\mathrm{IFOV}\sqrt{f_{fill}})|\end{aligned}",
                 note="Gaussian jitter σ_j, linear smear at line-of-sight rate ω, and the pixel aperture."),
            dict(tex=r"\begin{aligned}\mathrm{MTF}_{turb} &= e^{-3.44\,(\lambda\xi/r_0)^{5/3}}\\ r_0 &= \left(0.423\,k^2\!\int_0^R C_n^2(s)\,(1 - s/R)^{5/3}\,ds\right)^{-3/5}\end{aligned}",
                 note="Fried long-exposure turbulence MTF; spherical-wave Fried parameter r_0 along the slant path."),
        ],
        keys=["optics.aperture_diameter_m", "optics.focal_length_m", "optics.obscuration_ratio",
              "optics.wfe_rms_waves_at_band_center", "optics.jitter_urad_rms", "optics.los_rate_urad_s",
              "detector.pitch_um", "detector.fill_factor", "atmosphere.cn2_surface"],
        functions=["irsense.optics.Optics.mtf_system", "irsense.optics.mtf_diffraction", "irsense.optics.mtf_wfe",
                   "irsense.optics.mtf_jitter", "irsense.optics.mtf_smear", "irsense.optics.mtf_pixel",
                   "irsense.optics.mtf_turbulence", "irsense.propagation.fried_from_integral",
                   "irsense.engine._ensquared_energy"],
        confidence=["optics"],
    ),
    "noise": dict(
        title="Noise budget vs range",
        summary=("Which noise source limits each range. Temporal terms add in quadrature and shrink with frame "
                 "averaging; residual fixed-pattern noise does not."),
        equations=[
            dict(tex=r"\sigma_{temp} = \frac{\sqrt{N_{ph} + N_{dark} + \sigma_{read}^2 + \sigma_q^2}}{\sqrt{n_{fr}}}",
                 note=("Shot noise of photo-electrons N_ph (scene + optics self-emission), dark-current shot noise, read "
                       "noise and quantisation σ_q = LSB/√12, averaged over n_fr frames.")),
            dict(tex=r"\sigma_{fpn} = f_{fpn}\,N_{ph}, \qquad \sigma = \sqrt{\sigma_{temp}^2 + \sigma_{fpn}^2}",
                 note="Residual non-uniformity after correction, a fixed fraction of the photo-charge."),
            dict(tex=r"\dot N_{self} = A_{pix}\Omega_{eff}\!\int\! \frac{\varepsilon_{opt}B(T_{opt}) + (1 - \eta_{cs})B(T_{hous})}{hc\tilde\nu}\,S\,d\tilde\nu",
                 note="Background from warm optics (emissivity ε_opt) and imperfect cold shielding (efficiency η_cs)."),
        ],
        keys=["detector.read_noise_e", "detector.dark_current_e_s", "detector.fpn_fraction", "detector.full_well_e",
              "detector.adc_bits", "processing.frames_integrated", "optics.emissivity_total", "optics.optics_temp_k",
              "optics.cold_shield_efficiency"],
        functions=["irsense.detector.Detector.noise", "irsense.detector.Detector.self_emission_rate"],
        confidence=["radiometry"],
    ),
    "geometry": dict(
        title="Camera and target geometry at the detail range",
        summary=("Where the camera, the line of sight and the target are, which faces of the target box the camera "
                 "sees, and how big the target appears in the field of view. It is the projection the detection chain "
                 "uses, so what is drawn is what is scored."),
        equations=[
            dict(tex=r"\begin{aligned}A_{nose} &= W H \cos\delta\,\max(\cos a, 0), & A_{tail} &= W H \cos\delta\,\max(-\cos a, 0)\\ A_{side} &= L H \cos\delta\,|\sin a|, & A_{top} &= L W \sin\delta\end{aligned}",
                 note=("Visible projected area of each face of a box (length L, width W, height H) at aspect angle a "
                       "(0° nose-on) and depression δ. Their sum is the silhouette area.")),
            dict(tex=r"L_{tgt} = \sum_i \frac{A_i}{\sum_j A_j}\,L_i, \qquad L_{hot} = \varepsilon_h B(T_h)",
                 note=("The target radiance is the area-weighted mean of its visible faces (each with its own material "
                       "and temperature offset) and an optional grey-body hot spot.")),
            dict(tex=r"\mathrm{FOV} = 2\arctan\!\left(\frac{n\,p}{2f}\right)",
                 note="Field of view of n pixels of pitch p behind a focal length f, per axis."),
        ],
        keys=["platform.altitude_agl_m", "platform.depression_deg", "platform.los_azimuth_deg", "scene.target.altitude_agl_m",
              "scene.target.length_m", "scene.target.width_m", "scene.target.height_m", "scene.target.aspect_deg",
              "scene.target.hotspot_area_m2", "optics.focal_length_m", "detector.pitch_um", "detector.format_px"],
        functions=["irsense.engine.view_geometry", "irsense.engine.target_geometry", "irsense.engine.face_areas",
                   "irsense.engine.target_radiance_parts"],
        confidence=["optics", "thermal"],
    ),
    "image": dict(
        title="Synthetic image at the detail range",
        summary=("One noisy frame of the target as the detector would sample it: the blurred target footprint, "
                 "Poisson shot noise, Gaussian read noise, a fixed gain pattern and ADC quantisation."),
        equations=[
            dict(tex=r"\bar N_{ij} = N_b + F_{ij}\,(N_t - N_b) + N_{self} + N_{dark}",
                 note="Mean charge per pixel; F_ij is the blurred target footprint sampled on the pixel grid."),
            dict(tex=r"\begin{aligned}N_{ij} &= \frac{\mathrm{Poisson}(n_{fr}\bar N_{ij})}{n_{fr}} + \mathcal N\!\left(0, \tfrac{\sigma_{read}^2}{n_{fr}}\right)\\ &\quad + g_{ij}\,N_{ph,ij}\end{aligned}",
                 note="Frame-averaged shot and read noise; g_ij is a fixed per-pixel gain error with standard deviation f_fpn."),
            dict(tex=r"N_{ij} \to \mathrm{LSB}\cdot\mathrm{round}(N_{ij}/\mathrm{LSB}), \quad \mathrm{LSB} = \frac{N_{well}}{2^{b}}",
                 note="ADC quantisation and clipping to the full well."),
        ],
        keys=["detector.read_noise_e", "detector.fpn_fraction", "detector.adc_bits", "detector.full_well_e",
              "processing.frames_integrated", "processing.phase_mode", "scene.target.length_m",
              "scene.target.height_m"],
        functions=["irsense.engine.render_image", "irsense.sensor.peak_pixel_fraction"],
        confidence=["radiometry", "thermal", "clutter"],
    ),
}


def all_explainers() -> dict:
    """Explainers plus confidence tags (with validation numbers): the ``/api/explain`` payload."""
    return dict(plots=EXPLAINERS, confidence=confidence(), validation=validation_summary())
