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
