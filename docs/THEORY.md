# irsense theory notes

Equations behind each number the model reports, with the module that computes it and the source.
This file grows phase by phase; Phase 7 completes it. The signal chain overview is in `README.md`.

## Staged evaluation (`engine.py`)

The chain is evaluated in four stages so an interactive edit recomputes only what it changes:
thermal state → atmosphere and illumination → path spectra (per range) → sensor and detection.
Each of the first three is cached under a hash of exactly the configuration values it reads.
Staging changes no equation: the three example configurations reproduce the pre-refactor results to
1e-6 relative (`tests/test_golden.py`), and cached results equal uncached ones bit for bit
(`tests/test_cache.py`).

## Surface energy balance solver (`scene.py`)

Ground temperature follows 1-D heat conduction on a 27-node grid, stepped with backward Euler.
The surface node carries the energy-balance flux F(T₀), linearised by Newton's method:
F(T) ≈ F(T₀*) + F′ (T − T₀*). Each step solves

    (A₀ − F′ e₀ e₀ᵀ) T = C/Δt · T_old + e₀ (F − F′ T₀*)

where A₀ (heat capacity over Δt plus conductances, tridiagonal) does not change during the run.
A₀ is inverted once; the solution then follows from the Sherman–Morrison identity
(Golub & Van Loan, *Matrix Computations*, 4th ed., §2.1.4):

    T = y + z · F′ y₀ / (1 − F′ z₀),   y = A₀⁻¹ b,   z = A₀⁻¹ e₀

The Newton iteration needs only the surface value, T₀ = y₀ / (1 − F′ z₀), so the full vector is
formed once per step. This equals the banded LU solution to round-off (≤ 4×10⁻¹¹ K over a diurnal
cycle; `tests/test_engine.py::test_fast_seb_solver_matches_banded_reference`) and is about ten
times faster.

## Thermal-detector time constant (`optics.py`, `sensor.py`)

A microbolometer responds to a step in irradiance as 1 − e^(−t/τ). When the scene moves across
the array at angular rate ω (the residual line-of-sight rate, `optics.los_rate_urad_s`), the
temporal response smears the image into an exponential line-spread function of length L = ω τ
along the motion direction. Its transfer function is the Fourier transform of that exponential:

    MTF_τ(ν) = |1 / (1 + j 2π ν L)| = 1 / √(1 + (2π ν L)²)

(Holst, *Electro-Optical Imaging System Performance*, 5th ed., §10.6; Kruse, *Uncooled Thermal
Imaging*, ch. 2). irsense applies it along x, the same axis as integration smear, to the
peak-pixel fraction and to the TTP system MTF, for `detector.kind = thermal` only.
`detector.thermal_time_constant_ms` sets τ. With ω = 0 the factor is exactly 1.
Hand check: MTF_τ = 1/√2 at ν = 1/(2π L).

The model assumes the quoted NETD already includes the bolometer's own temporal bandwidth, so τ
does not change the noise.

## Focal-plane geometry (`engine.sensor_figures_of_merit`)

For an N_x × N_y array of pitch p behind focal length f:

    FOV_x = 2 atan(N_x p / 2f),  FOV_y = 2 atan(N_y p / 2f),  FPA size = N p

(`detector.format_px`). IFOV = p / f is unchanged.

## Detection range (`engine.range_at_pd`)

Headline detection range at level P (0.5 and 0.9): the first range, going outward, where Pd falls
below P, interpolated linearly in ln R between the bracketing samples. If Pd ≥ P at the longest
range evaluated, the value is that range and is flagged `beyond` (a lower bound). If Pd < P at the
shortest valid range, the value is empty and flagged `never`.

## What changed: attribution by stage (`attribution.py`)

The photon SNR at each range depends on six groups of quantities: surface-leaving radiance of target and
background (temperature, emissivity, reflected sky and sun), path transmittance, path radiance, the
brightest-pixel fraction F (optics, jitter, turbulence, target size), the collection and detector chain
(including integration time and noise), and the detection threshold k. For an edit from configuration
*old* to *new*, both are evaluated at the same ranges and the effect of stage *i* on a metric m is the
symmetric one-at-a-time swap

    e_i = ½ [ (m(old, stage i new) − m(old)) + (m(new) − m(new, stage i old)) ]

A stage that did not change contributes exactly zero. Pd is non-linear, so Σ e_i differs from the total
m(new) − m(old); the difference is shown as "interaction". m is the range at Pd 0.9 when every evaluation
crosses 0.9 inside the sweep, otherwise 20 log₁₀(SNR_eff / k) at the detail range. A band edit changes the
spectral grid, so only the total is reported. Hand check (`tests/test_attribution.py`): a change of Pfa moves
only k, so the total is exactly 20 log₁₀(k_old / k_new). The SNR rebuilt from the stage parts equals
`engine.sensor_stage` to round-off (1e-12, tested).

Reference for one-at-a-time designs: Saltelli et al., *Global Sensitivity Analysis: The Primer* (Wiley, 2008).

## Uncertainty ensemble (`uncertainty.py`)

A sensitivity band, not a confidence interval: its spans are stated assumptions. Twelve members from a
fixed-seed Latin hypercube (McKay, Beckman & Conover, *Technometrics* 21, 239, 1979) vary: the background
temperature offset (uniform ±3 K, the README's stated uncertainty of the thermal model), one offset for the
target (uniform ±`scene.target.temperature_sigma_k`, default 3 K; the whole box is a single temperature, so
it moves as one), emissivity
offsets (±0.02), visibility (V/1.5, V, 1.5 V, stratified) and the path-integrated Cn² (log-uniform ×/÷3).
Temperature and emissivity act on surface-leaving radiance only; the thermal state is not re-solved. With
Cn² scaled by s the Fried parameter r₀ = (0.423 k² I)^(−3/5) scales by s^(−3/5) (tested to 1e-12). With
zero spans every member equals the nominal result (tested). The target span is a control, but it only sets the
width of the band: the nominal result and the thermal-stage caches do not depend on it (both tested).

## Sensitivity curves (`sensitivity.py`)

For each numeric control with a typical range, seven points (log-spaced if the control is logarithmic) are
evaluated at preview fidelity with the range sweep widened to 2–250 km so the Pd 0.9 crossing is found.
Points that fail validation (for example a band whose edges cross) are skipped. They show direction and
relative size, not exact values.

## Molecular band model and its LBLRTM reference (`atmosphere.py`, `scripts/fit_band_model.py`)

Molecular transmittance in each 20 cm^-1 bin is a Goody random band (Goody 1952; Goody & Yung 1989, ch. 4),
T = exp(-x / sqrt(1 + x / g)), where x is the weak-line optical depth (per-bin strength times the
Curtis-Godson absorber amount along the path) and g the line-overlap parameter (per-bin, times the
pressure-scaled amount for the mixed gases). Water adds a continuum term that scales with the water amount and
its pressure-broadened partner, N2 collision-induced absorption and ozone enter as separate amounts. The
form did not change in Phase 4; only the data it is fitted to did.

The reference is LBLRTM (Clough et al. 2005, JQSRT 91, 233) with AER line file v3.9 and MT_CKD 4.3 (Mlawer et al. 2012,
Phil. Trans. R. Soc. A 370, 2520), run molecular-only. A bin value is the mean of exp(-tau) over the bin
(boxcar of +-10 cm^-1), the same quantity the band model predicts. Fit cases and held-out cases are disjoint
by construction (`scripts/lblrtm/cases.py`, `check_disjoint`). Hand check: one isolated CO line integrates
to its tabulated line strength times column amount within 0.2 % (`tests/test_lblrtm_harness.py`). The
shipped numbers are in docs/VALIDATION.md and are generated from the data files.

## Shortwave: solar spectrum, scattering and the sky (`radiometry.py`, `propagation.py`, `engine._compute_atmos`)

**Sun.** The exo-atmospheric spectrum is the ASTM G173-03 extraterrestrial table (NREL; from SMARTS 2.9.2) over
0.28-4.0 um, converted to per-wavenumber units with E_nu = E_lambda 1e7 / nu^2 (lambda in nm), scaled by
(1 AU / r)^2, and continued beyond 4 um by the 5772 K blackbody scaled to join at 3.8-4.0 um. It replaces the
earlier 5772 K blackbody, which was low by 6.5 % in the band-integrated 0.9-1.7 um irradiance and 9 % in
1.0-2.5 um, and off by 10 % rms (up to 19 %) per 20 cm^-1 bin (measured against the table; it ignores the
Fraunhofer structure and limb darkening). `tests/test_swir.py` checks the total (the solar constant) and a
band energy against the table.

**Rayleigh.** tau_R(lambda) = 0.008569 lambda^-4 (1 + 0.0113 lambda^-2 + 0.00013 lambda^-4) at 1013.25 hPa,
lambda in um (Hansen & Travis 1974, as tabulated by Teillet 1990): 0.0973 at 0.55 um, within 1 % of Bodhaine
et al. (1999, eq. 30) over 0.55-1.7 um. Per layer the scattering coefficient is tau_R(lambda) rho_rel / H_0,
with rho_rel the air density relative to STP and H_0 = p_0 / (g m N_stp) = 7.99 km the standard column in
STP-density kilometres. The phase function is p(t) = 3/(16 pi)(1 + cos^2 t), without the small depolarisation
correction (about 1 %). Rayleigh scattering also attenuates every line of sight, in every band, though below
1e-4 at 4 um.

**Aerosol, fog, rain, cloud.** One Henyey-Greenstein phase function per path (asymmetry 0.7, from
`Hydrometeors.hg_asymmetry`; Henyey & Greenstein 1941), single-scatter albedo per component. One asymmetry
parameter for every particle type and wavelength is a simplification: real aerosol and cloud phase functions
differ and cloud droplets are more forward-peaked.

**Single-scatter radiance.** Along a path, dL_s = (beta_R p_R + beta_sca,h p_HG) E(z) T ds, with E(z) the solar
beam irradiance at the scattering height (the ground-level transmittance is *not* applied to high scatterers:
E(z) = E_0 T(ground->top) / T(ground->z) along the slant path to the sun; exact for Rayleigh and aerosol, a
ratio of two Curtis-Godson transmittances for the molecular part) and T the transmittance from the scatterer to
the sensor.

**Sky.** The sky radiance at each elevation is azimuth-averaged relative to the sun (closed form for Rayleigh,
quadrature for Henyey-Greenstein), which makes the sky independent of where the sensor looks and lets the
sky table stay a function of site and atmosphere only. The diffuse irradiance on the ground is
E_dif = sum_z E_n(z) (beta_R / 2 + f_down beta_sca,h) dz T_d(z): per horizontal area a layer dz scatters
E_n beta dz out of the beam (the cos of the zenith angle of the projected area cancels the 1/cos of the slant
path), the downward share is 1/2 for Rayleigh (exact, by symmetry) and f_down(sun elevation, g) for
Henyey-Greenstein (numerical integral over the downward hemisphere), and T_d is the transmittance of a
diffusivity path (secant 5/3). Clouds enter through the Kasten & Czeplak (1980) global-irradiance factor,
applied to the beam and to the diffuse term alike. A Rayleigh-only atmosphere must give
E_dif = tau_R E_n / 2 for small tau_R: `test_rayleigh_only_diffuse_irradiance_is_half_the_scattered_beam`.

**What single scattering leaves out, and how much.** Second and higher orders and the reflection of the
sky light off the ground and back into the sky are not modelled. A rule of thumb is that the second-order
term is of order omega times the scattering optical depth along the paths involved, relative to the first.
For the default atmosphere (23 km visibility) the vertical scattering optical depth of the aerosol is about
0.08 at 0.92 um, 0.05 at 1.25 um and 0.035 at 1.65 um (Rayleigh adds 0.012, 0.004 and 0.001); for 10 km
visibility it is 0.16, 0.11 and 0.07; for 5 km visibility 0.33, 0.23 and 0.17. So expect the sky and path
radiance to be low by a few to ten percent in clear air at high sun and by tens of percent in haze or at low
sun; clouds, fog and rain are worse. **This is an estimate from the rule of thumb. It was not measured against a
multiple-scattering code (none is installed in the build environment).** `validity.py` raises an amber
notice for SWIR bands in daylight when the visibility is below 10 km, or with fog, rain, more than 30 % cloud
cover, or the sun below 15 deg.

## Night sky and moonlight (`nightsky.py`)

OH airglow (Meinel bands, near 87 km) is the SWIR night background. The above-atmosphere zenith radiance is
built from three typical dark-site broadband surface brightnesses (J 15.9, H 14.0, Ks 15.0 mag arcsec^-2,
airglow only), converted with the Vega zero points of Cohen, Wheaton & Megeath (2003) and
1 arcsec^2 = 2.3504e-11 sr, and given a coarse spectral shape between the three band centres. Slant
brightening is the van Rhijn factor [1 - (R/(R+h))^2 sin^2 z]^(-1/2), h = 87 km; the light is attenuated by
the line-of-sight transmittance of the lower atmosphere. Moonlight is direct only, at 2.4e-6 of the solar
irradiance for a full moon, with the Krisciunas & Schaefer (1991) phase law 10^(-0.4 (0.026|a| + 4e-9 a^4)),
and is reflected by the ground like sunlight (no scattered moon sky). Both are approximate (airglow varies by a
factor of two to three with site and time, and the in-band line structure is not resolved); the amber notice
and the `site.airglow_scale` control say so. Twilight sky is not modelled.

## Detector dark current (`detector.dark_current_scale`)

For a photon detector the dark current at the operating temperature T is scaled from the value given at a
reference temperature T_ref as D(T)/D(T_ref) = (T/T_ref)^3 exp[(E_g/k)(1/T_ref - 1/T)], the diffusion-limited
junction current (proportional to n_i^2), with the gap from the QE cut-off wavelength, E_g = 1.2398/lambda_c eV
(Rogalski 2011, ch. 5; the empirical Rule 07 of Tennant et al. 2008 has the same exponential dependence on
lambda_c T). A larger gap has the steeper dependence, so 10 K of warming multiplies a 5.3 um cut-off
detector's dark current by about 80 and a 12.4 um one's by about 8, but the long-wave detector starts from a
far higher value. At low temperature generation-recombination and tunnelling take over; the scaling is then an
upper-end estimate of what cooling buys, not a device model. With the default T = T_ref nothing changes.

## Structured clutter (`clutter.py`, `engine.sensor_stage`)

Noise-limited detection assumes the only thing hiding the target is uncorrelated noise, which more light or
more frames averages away. Structured background (texture, cloud edges, tree lines) is different: it is
the same in every frame and scales with the signal, so it sets a floor on SNR (the signal-to-clutter ratio,
SCR). This section is the model for it. It is **off by default** and **not fitted to any measurement**.

**Field.** The background's surface-leaving radiance varies as a stationary, isotropic random field with
rms `sigma` (the control `scene.clutter_rms_fraction`, a fraction of the mean in-band, atmosphere-attenuated
surface-leaving signal, so one control serves thermal and reflective bands) and the two-dimensional power spectrum

    S(f) = sigma^2 C (1 + (2 pi f theta_c)^2)^(-p/2),    C = 2 pi theta_c^2 (p - 2),   p > 2,

with `f` in cycles/rad and `theta_c = L_c / R` the correlation angle of the ground correlation length
`L_c` (`scene.clutter_corr_length_m`) at slant range `R`. `C` makes the integral of `S` over the plane equal
`sigma^2`: `sigma` is the rms at resolutions much finer than `L_c`. Power-law spectra with an outer scale are
the standard description of natural clutter (Schmieder & Weathersby, IEEE Trans. Aerosp. Electron. Syst.
AES-19, 1983, on clutter vs resolution); p about 3 is a typical natural-scene value, and the default is an
assumption.

**Filtering.** The detector sees the field through the system MTF `T(f)` (optics, turbulence, smear, pixel;
the same function as in the TTP plot) and a background-removal step, a Gaussian-weighted local mean of
standard deviation `s` subtracted from each pixel, `H(f) = T(f) (1 - exp(-2 pi^2 s^2 f^2))`. The window is
`processing.clutter_window_px` pixels wide (`s` is half of it), but never narrower than three target
extents, so that a resolved target is not subtracted along with its surroundings. The filtered rms is

    sigma_f^2 = sigma^2 int_0^inf 2 pi f S(f) |H(f)|^2 df,

evaluated numerically on 160 log-spaced frequencies up to twice the Nyquist frequency.

**Detection.** The clutter term in electrons (photon detectors) or weighted radiance (thermal) is
`sigma_clut = (sigma_f/sigma) sigma tau L_b`, the background signal `tau L_b` through the band response times
the integration time. It enters in quadrature with the noise, `sigma_total = sqrt(sigma_noise^2 + sigma_clut^2)`;
`SNR = dN / sigma_total` and `SCR = |dN| / sigma_clut`. Because `sigma_clut` is static it is not reduced by
`frames_integrated`, and because it is proportional to the background signal it does not fall with a larger
aperture or longer integration: in the clutter-limited regime SNR tends to SCR.

**Checked by test (`tests/test_clutter.py`).** The unfiltered variance integral against the closed form
`1 - (1 + (2 pi f_max theta_c)^2)^(-(p-2)/2)` by hand (agreement 3e-4 relative); the total variance equals
`sigma^2`; background subtraction removes large scales; `sigma_clut` is linear in `sigma`; quadrature sum;
SNR approaches SCR when clutter dominates and then does not improve with 64 frames; off-by-default results
are bit-identical to before.

**Not modelled, and not compared with anything.** Anisotropy and ground foreshortening (the correlation length
is taken as seen across the line of sight), aliasing of clutter above the Nyquist frequency, clutter in the
path radiance (clouds, haze structure), edges and discrete clutter objects, and the non-Gaussian tails of real
clutter that set the actual false-alarm rate. The Gaussian threshold is still used, so Pd with clutter is
optimistic. The default correlation length and exponent are placeholders. Measured clutter statistics of the
scene of interest should replace them.

## Target faces and hot spot (`engine.face_areas`, `engine.target_radiance_parts`)

The target is a box (length L along its long axis, width W, height H). The aspect angle `a` is the angle between
the long axis and the horizontal line of sight seen from above (0 = nose-on, 90 = broadside, 180 = tail-on) and
`d` is the depression angle. A face of area A with outward normal n shows a projected area A max(0, n.s) to a sensor in
direction s. By hand, for the four faces that can be seen:

    nose  W H cos d max(cos a, 0)      tail  W H cos d max(-cos a, 0)
    side  L H cos d |sin a|            top   L W sin d

For a convex box their sum is the silhouette area (`tests/test_geometry.py` checks it against the convex hull of the
projected vertices for 21 aspect/depression pairs). Nose-on, broadside and tail-on silhouettes are exactly the
bounding rectangle `across x (along sin d + H cos d)`; oblique views are a hexagon, and the detection chain
(which samples a rectangle) uses the equal-area rectangle, both sides scaled by sqrt(silhouette / bounding area).

Each face can have its own material and a temperature offset from the target skin temperature, which is the only
temperature the thermal model solves; the offsets are assumptions. The target radiance is the area-weighted mean of
the visible faces' surface-leaving radiance. An optional **hot spot** of area A_h (capped at the end-face area) on the
nose or tail is a grey body `L = eps_h B(T_h)` at its own absolute temperature; it replaces its own area on that end
face and is visible only from that end. The hot spot has no reflected term and is not part of the skin-temperature
responsivity or of the temperature-uncertainty ensemble.

Not modelled: wings, rotors and other shapes (a box only), per-face solar heating and shadowing, plume gas
emission (a band-selective, non-grey emitter that dominates real exhaust signatures), reflected light off
one face onto another, and the angular (BRDF) dependence of face radiance. With default face settings every face is
the target material at the skin temperature, and the result is identical to the single-surface target.

## Airborne target and the background behind it (`engine.background_kind`, `engine._compute_path`)

`scene.target.altitude_agl_m` is the height of the target's base above the ground (0 = on the ground, the original
case, unchanged). The line of sight runs from the sensor (height h_s) to the aim point (altitude plus half the target
height) with the existing effective-radius geometry (`atmosphere.depression_for_range`); the depression angle is
negative when the sensor is below the target.

What lies *behind* the target decides the background radiance, so each range gets a second path along the same line
of sight, beyond the target:

* **"same"** (target on the ground): the background is the ground at the target's range: `tau L_ground + L_path`, as before.
* **"ground"** (sensor looks down past an airborne target): the ray meets the ground at slant range
  `atmosphere.range_to_height(h_s, dep, 0)`; the background is `tau_bg L_ground + L_path,bg` over that longer path.
* **"sky"** (the ray never meets the ground: looking up or level, including rays above the horizon dip): the
  background is the path radiance out to 50 km, with no surface term. At night this is exactly the existing
  `propagation.sky_radiance` for that elevation (checked in `tests/test_geometry.py`); by day it adds
  single-scattered sunlight using the actual scattering angle of the look direction, like the target path.

The target's own path, turbulence and blur are unchanged. Clutter scales with the background signal: the attenuated ground
signal, or the sky radiance itself. Looking up the sensor sees the target's underside, a fifth face (`bottom`, area
`L W max(-sin d, 0)`) whose silhouette share is checked against the convex hull of the projected box for depressions of -60° to
25° (`tests/test_geometry.py`).

**Approximations, all flagged by an amber validity notice:** the skin temperature in thermal mode comes from the
surface energy balance with ground-level weather (no lapse rate, no airspeed heating, no recovery temperature); face
illumination uses ground-level sky and sun irradiance, and the underside reflects the same sky/sun model rather than
ground-reflected light; the background ground point uses the target's depression angle (the true angle at the ground
differs slightly by curvature); and stage attribution ("what changed") is not available because the background is a
second path. None of it was compared with a reference code or data. In fixed-depression geometry mode the target's
altitude follows from the range, so the altitude control is ignored there.

## IRST page: point-source chain (`irst.py`)

A second page for searching for a small source at a stated false-alarm rate. It has its own configuration
(`irst_config.py`) and shares only the engine stages (atmosphere, paths, detector, optics) with the imager; the imager's
inputs and results do not depend on it. The source is generic: a grey body with a temperature, an area and an emissivity.
Each step below is a formula that `tests/test_irst.py` checks by hand.

1. Intensity, `I(ν) = ε A B(ν, T) + (1 − ε) A (E_sky + E_sun) / π` [W sr⁻¹ (cm⁻¹)⁻¹], with `B` Planck's spectral radiance
   per wavenumber. The second term is the sky and sun light a grey, diffuse body reflects, with the illumination of level
   ground (as the imager page uses for its target), whatever the source's height and shape.
2. Excess irradiance at the aperture, `E(ν) = [I(ν) − A L_beyond(ν)] τ(ν, R) / R²`: the inverse-square law with the band-model
   path transmittance, less the light the source hides. `L_beyond = (L_b − L_path) / τ` is the radiance arriving at the
   source from beyond it: the apparent background less the path radiance of the air in front of the source, traced back
   through that air. For a surface right behind the source this is the contrast `A (L_target − L_background) τ / R²`. A plume hides `ε_gas(ν)` of its area (Kirchhoff).
   `E` and the signal are negative when the source is darker than its background; a source like its surroundings gives none.
3. Electrons per frame, `S = F t A_ap τ_opt ∫ S_det(ν) E(ν) / (h c ν) dν`, with `A_ap = π D² (1 − ε_obs²) / 4`. `S_det`
   is the filter times the quantum efficiency. `F` is the fraction of the point image the brightest pixel's active area
   collects: the inverse transform of the system MTF (optics, wavefront error, jitter, Fried-parameter turbulence), sampled
   on a 5× lattice; the 25 source positions on that lattice are averaged (or the worst/best taken) per the pixel-phase
   setting. For a blur much smaller than the pixel `F → 1`, and for a blur much wider than the pixel `F` scales with the
   active area (both tested).
4. Noise: the imager's photon noise budget for the background pixel (shot noise of background and signal, dark shot, read,
   quantisation, fixed pattern; averaging `N` frames divides all but the fixed pattern by √N), plus structured clutter
   from the same parametric model as the imager with the correlation length fixed in angle (mrad) instead of metres.
   The background is the sky path radiance, or the ground through its own path when the sensor looks down past the source.
   Clutter is removed by a local-mean subtraction and the system MTF, not by a matched filter, so it is called "clutter
   after local-mean subtraction" here. `σ² = σ_noise² + σ_clutter²`.
5. Single look, `Pd₁ = Q(k − |SNR|)`, `SNR = S/σ`, `k = Q⁻¹(Pfa / 2)` (Gaussian noise). Both signs are tested, so each gets
   half of the false alarms, as on the imager page.
6. M-of-N confirmation, `P_MN(p) = Σ_{j=M..N} C(N,j) p^j (1−p)^(N−j)`, applied to `Pd₁` for the confirmed Pd and to the
   per-look `Pfa` for false alarms (the same pixel must fire; there is no association gate).
7. False-alarm rate, `FAR = 3600 · N_pix · (f / N_avg) · P_MN(Pfa)` per hour, with frame rate `f` and `N_avg` frames averaged
   per look. The page takes the allowed `FAR` and solves for `Pfa` by bisection (the result is checked back through the formula).

### Scan and search

`irst.scan_timing`: *staring* holds one field of view, window time `N N_avg / f`. *Step-stare* uses `ceil((FOR − FOV)/(FOV (1 − overlap))) + 1`
tiles per axis, each costing the window time plus the settle time; revisit = tiles × that. *Panoramic* sweeps azimuth at rate `ω`: a point
source is in the field of view for `FOV_az / ω` seconds, holding `floor(t f / N_avg)` looks (fewer than `M` means Pd = 0); bars =
`ceil((FOR_el − FOV_el)/(FOV_el (1 − overlap))) + 1`; revisit = bars × `FOR_az / ω`; the image moves `ω t_int` during an integration, so
`t_int ≤ smear_limit × IFOV / ω`. The integration time is also capped at the frame period. No turnaround, acceleration or gimbal dynamics:
revisit times are lower bounds. The sun-exclusion check is the smallest angle between the sun and the field of view (staring) or regard,
sampled on a grid. False alarms per scan = rate × revisit time.

**Cumulative Pd** is `1 − (1 − Pd)^k` for `k` independent scans of an unmoving source.

**Fluctuation.** With the log-normal option the signal (light added and light hidden) is multiplied by `x`, `ln x ~ N(−σ²/2, σ²)` (so `E[x] = 1`), one draw per dwell shared
by its `N` looks and independent between scans: `Pd = E_x[ P_MN(Q(k − x |SNR|)) ]`, by Gauss–Hermite quadrature (checked against Monte Carlo).

### Backgrounds

*Clear sky / ground* as on the imager page. *Cloud* (when the sight line reaches the layer beyond the source): a grey layer at the air temperature of its
height, emissivity `ε = 1 − exp(−r τ_vis)` with the IR/visible ratio `r` an assumed input, diffuse reflection `r_eff (E_sky [+ E_sun_horiz]) / π`
with `r_eff = R_c (1 − exp(−τ_vis))`, and the radiance from beyond the cloud it transmits, `(1 − ε − r_eff) L_beyond`; seen through the path
to the cloud, `L = τ_c L_cloud + Lp_c`. Zero optical depth gives exactly the clear sky (tested). Cloud-edge clutter is a two-level mixture,
`σ = |L_cloud − L_clear| √(p (1 − p))` for edge density `p`, filtered like other clutter. *Sea*: emission and reflected sky of the built-in water
material at the chosen temperature plus the Cox–Munk glint (Cox and Munk 1954, J. Opt. Soc. Am. 44, 838): isotropic Gaussian slopes with
`σ² = 0.003 + 0.00512 W`, facet tilt from `cos 2ω = s·v`, `L = E_n ρ(ω) p / (4 cos θ_v cos⁴β)` with `E_n` the beam irradiance normal to the sun
(the closed form at the mirror geometry is tested), Fresnel `ρ` for `n = 1.33` at all wavelengths.

**Band comparison** re-runs the same case in each band preset (generic detector-family defaults from `bands.py`).

**Worked example:** `docs/IRST_EXAMPLE.md` recomputes one case independently of `irst.py`; `tests/test_irst_example.py` enforces agreement.

**Synthetic image.** `render_sky_image` draws one frame at one range: mean background, a Gaussian random clutter field built in the Fourier
domain with the power spectrum of the clutter model (amplitude sqrt(S)·MTF, DC removed, tile twice the image size so it is periodic and
limited by the pixel Nyquist frequency), an optional two-level cloud-edge field, Gaussian noise at the budget's sigma, and the source placed
with the sub-pixel energy fraction at a random phase and scaled by one log-normal draw. The detection statistic is the local-mean-subtracted
frame over sqrt(noise² + residual clutter²). Test: the clutter field's variance matches the analytic filtered fraction, the statistic's
std is about 1 without a source, and the mean peak statistic is close to the model SNR. It is one random sample of the assumptions, not
real sky or measured data.

**Not modelled:** target plume, hot parts, recovery-temperature heating and warning time (left out by decision), scan
dynamics, heavy-tailed noise, multiple scattering in cloud. **Not compared with any reference or measurement:** the clutter and cloud
parameters, the source parameters, the glint model and the Gaussian tail are assumptions, flagged by amber notices; the atmosphere and
detector parts carry the imager's validation (docs/VALIDATION.md), and paths longer than the validated horizontal length are extrapolated and flagged.

## Validity envelope (`validity.py`)

Bounds are read from the shipped data files: the band-model wavenumber grid (fitted range) and the held-out
LBLRTM paths (sensor altitudes, horizontal path lengths, slant depression angles). Wavefront error above
0.18 waves is flagged because the Shannon/Hopkins approximation is stated valid to about that value; sun
below 10° because the single-scatter solar path radiance is least accurate at low sun. A computed well fill
above 1 is flagged because the model does not clip at full well.
