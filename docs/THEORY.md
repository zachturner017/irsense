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

## Validity envelope (`validity.py`)

Bounds are read from the shipped data files: the band-model wavenumber grid (fitted range) and the held-out
LBLRTM paths (sensor altitudes, horizontal path lengths, slant depression angles). Wavefront error above
0.18 waves is flagged because the Shannon/Hopkins approximation is stated valid to about that value; sun
below 10° because the single-scatter solar path radiance is least accurate at low sun. A computed well fill
above 1 is flagged because the model does not clip at full well.
