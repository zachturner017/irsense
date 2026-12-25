# irsense — physics-based EO/IR sensor responsivity model

Models radiometric sensor response (electrons, SNR, Pd, NETD, TTP task probability) as a function of
**range, ground scene, time of day and weather**, for photon (cooled MWIR/LWIR) and thermal (microbolometer) detectors.

```
pip install -e .            # numpy, scipy, matplotlib, pyyaml
irsense run configs/mwir_uav_baseline.yaml -o out/baseline      # ~13 s with sweeps, ~2 s with --no-sweeps
irsense check configs/mwir_uav_baseline.yaml                     # validate + print resolved config
irsense validate                                                 # atmosphere vs held-out LBLRTM (--reference lowtran7 for the Phase 0 regression)
irsense materials                                                # built-in ground/target materials
irsense schema                                                   # control schema (JSON) for the web UI
irsense wyrmsight check                                          # validate the Wyrmsight campaign content (docs/WYRMSIGHT_*.md)
irsense wyrmsight solve ch2-p3-climb                             # judge every candidate design; show the pass region
irsense wyrmsight freeze ch2-p3-climb                            # write the solved requirement and fairness designs into the YAML
irsense wyrmsight export my.wyrmsight.json -o study.md          # build the trade study (Markdown) from a save file
pytest                                                           # physics, golden-result, cache, latency, schema and API tests
```

## Web app (MVP: cooled photon imagers)

An interactive explorer for cooled MWIR/LWIR photon-detector imagers. Every simulation input is a
control in the left rail, generated from the config schema; the seven plots update as you drag. The
Python engine is the only physics implementation: the browser only draws what the server returns.
The engine evaluates in cached stages (`engine.py`), so a control change recomputes only what it
affects. Each edit is answered first at preview fidelity (every second range, shortened thermal
spin-up if needed) and then at full fidelity.

```
pip install -e '.[web,dev]'          # or, pinned: pip install -r requirements-lock.txt && pip install --no-deps -e '.[web]'
irsense serve                        # http://127.0.0.1:8000  (binds to this machine only)
```

`/` is a landing page with two choices: **Learn it: Wyrmsight** (the game, `/?view=wyrmsight`; the default) and
**Explore the engine**, the imager page (`/?view=imager`) and the IRST page (`/?view=irst`). Old imager share links
(`/#c=...`) still open the imager. Inside the game, the engine pages are under **Expert tools** in the menu.

The built frontend is committed in `web/dist/`, so no Node.js is needed to run it. It works fully
offline: no CDN, web fonts, analytics or remote assets, and a Content-Security-Policy that allows
only the serving host.

| Plot | What it shows |
|---|---|
| 1 Pd and SNR vs range | Pd and peak-pixel SNR (two stacked charts, shared range axis); the threshold; detection ranges at Pd 0.5 and 0.9 |
| 2 Radiometric budget | at the chosen range: charge in the well by source, target contrast with and without the atmosphere, noise terms (electrons) |
| 3 Spectra | target, background and path radiance, transmittance and system response; drag the shaded band's edges to change the filter |
| 4 Contrast vs local time | target and background temperatures over a day and their difference; thermal crossovers marked; click to set the hour |
| 5 MTF and ensquared energy | MTF components and the band-weighted system MTF; ensquared energy vs square size |
| 6 Noise budget vs range | each noise term and the total; the dominant term labelled per range interval |
| 7 Synthetic image | one noisy frame of the target at the chosen range, with a noise-seed control |

Top bar: preset (illustrative examples), band switch (MWIR and LWIR set illustrative detector-family
values; SWIR and extended SWIR are InGaAs presets, also illustrative, with approximate solar scatter, night sky and reflectance, flagged in the validity panel), pin a reference (dashed overlay on
plots 1, 4, 5 and 6), share link, export (results CSV, YAML save and load). Each plot has PNG and
CSV buttons. The URL holds the config as a diff from the defaults, plus the chosen range and seed.

Teaching layer (Phase 3):

* **How this is computed**: every plot has a button that opens a right-hand drawer with its equations
  (KaTeX, bundled), the config keys that feed it (click one to jump to the control) and the functions
  that compute it. Text and equations live in `src/irsense/explain.py`; a test checks that every key and
  function exists.
* **Confidence tags** under each plot say what has been checked: transmittance against held-out LBLRTM
  paths (numbers computed from `irsense validate`), everything else as unit-tested only, thermal state
  *not field-validated*, clutter *off by default, illustrative when on*.
* **Validity envelope**: inputs outside what the model was fitted or checked for (band grid, sensor
  altitude, slant angle, wavefront error, low sun) get an amber badge on the control and a summary chip in
  the top bar; a pixel over-filling its well is flagged too. Bounds come from the shipped data files.
  Values past hard limits are refused (red) and never sent.
* **What changed**: after an edit pauses, a chip splits the change in range at Pd 0.9 between surface
  radiance, transmission, path radiance, blur, collection/detector/noise and threshold
  (`src/irsense/attribution.py`, `docs/THEORY.md`).
* **Sensitivity sparklines** beside each numeric control: range at Pd 0.9 as that control sweeps its
  typical range, with everything else held (background job, preview fidelity, restarted after you pause).
* **Uncertainty** toggle: a 12-member ensemble over surface temperature, emissivity, visibility and
  turbulence shades the Pd plot and shows the spread of the headline ranges.
* **Guided** scenarios (7): each applies a few configurations to step through and states what the model
  shows; `tests/test_scenarios.py` checks every claim against the model.

Frontend development (Node 20.19+ or 22.12+, as Vite 8 requires):

```
cd web
npm ci
npm run dev          # Vite dev server on :5173, proxies /api to irsense serve on :8000
npm run build        # type-check and rebuild web/dist (commit the result)
npm run e2e          # Playwright suite against irsense serve, network to other hosts blocked
```

| Endpoint | Purpose |
|---|---|
| `GET /api/schema` | every config key with type, unit, hard limits, step, default, typical range, group, help, validity note |
| `GET /api/presets` | the example configs and their scenarios (illustrative) |
| `POST /api/evaluate` | `{config, ranges_km?, fidelity?}` → results, headline detection ranges, timing, provenance (model version, data-file hashes, config hash) |
| `WS /api/stream` | send `{id, config}`; receive a preview result then the full one; a newer request cancels an older one |
| `POST /api/sweep`, `GET`/`DELETE /api/sweep/{id}` | one-parameter sweep as a background job with progress (max 2 at once) |
| `GET`/`POST /api/export/{csv,yaml}` | results as CSV, config as YAML |
| `POST /api/import/yaml` | YAML text → validated config (scenarios dropped) |
| `GET /api/explain` | per-plot equations, keys, functions and confidence tags (with validation numbers) |
| `GET /api/guided` | the guided scenarios |
| `POST /api/attribute` | `{old, new}` → change in range at Pd 0.9 by stage |
| `POST /api/sensitivity` | `{config, keys?}` → background job; poll `GET /api/sweep/{id}` for partial curves (one at a time) |

The WebSocket also takes `attribute_from` (a config) and `ensemble` (member count, 2–32) and then sends
`attribution` and `ensemble` messages after the full result, once you have paused.
The A/B compare view opens a second stream for configuration B (no ensemble or attribution); the two streams are independent and the share link carries B as `b=`.

`/api/evaluate` and the WebSocket also accept `detail: {range_km, seed}` and then return the
single-range data for plots 2, 3, 5 and 7 plus the 24-hour curves for plot 4.

`config` may be partial: keys left out take their defaults. The API applies the same validation as
the CLI and refuses `scene.materials` (server file paths) and `scenarios`. The OpenAPI description
is at `/api/openapi.json` (FastAPI's Swagger page is disabled because it loads from a CDN).

Outputs per run: `report.html` (self-contained), 15 PNG figures, one CSV per scenario, `summary.json`.

### IRST page (point-source search)

`/?view=irst` (the **IRST** switch in the top bar) is a separate page with its own, narrower controls: a generic grey-body
source (temperature, area, emissivity) seen by its contrast with the background it hides, sensor and atmosphere, angular clutter, and detection set by an allowed false-alarm
rate with M-of-N confirmation. It shares only the physics stages with the imager; the imager page, its configs and results
are unchanged. Its presets are in `configs/irst/` and are generic, illustrative assumptions. Search timing (staring, step-stare, panoramic), cumulative Pd and
cloud/sea backgrounds, a synthetic one-range sky image (one random draw of the assumed statistics), a band comparison and a worked example (`docs/IRST_EXAMPLE.md`) are included. The clutter, the cloud and sea
models, the source and the Gaussian noise tail are assumptions (see `docs/THEORY.md`, "IRST page").

## Install and run offline (fresh clone)

Needs Python 3.12 or newer (3.13 is what the lockfile was built and tested on). Node.js is not needed: the built frontend is committed.
Only the install step touches the network (PyPI); after it, nothing does.

```
git clone <this repository> && cd irsense
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-lock.txt && pip install --no-deps '.[web]'     # or: pip install --no-deps -e '.[web]' while developing
irsense serve                                                              # http://127.0.0.1:8000 ; imager /?view=imager, IRST /?view=irst
```

A non-editable install bundles the example configs and the built frontend into the package (`irsense_server/_bundle/`, copied by
`setup.py`), so it does not need the source tree. For an air-gapped machine, download the wheels listed in `requirements-lock.txt`
on a connected machine (`pip download -r requirements-lock.txt -d wheels`), copy `wheels/` over and install with
`pip install --no-index --find-links wheels ...`.

**Limits the server enforces:** request bodies 1 MB; at most 400 ranges per imager request and 120 per IRST request; 64 sweep values;
two concurrent sweep jobs; IRST calculations two at a time with at most six waiting (then HTTP 429); synthetic images 16–128 px;
server binds 127.0.0.1 unless `--host` says otherwise (it prints a warning).

**Accessibility:** controls are keyboard operable, charts and images carry text labels and every chart has a CSV export, and the two pages pass
automated axe-core WCAG 2 A/AA checks in light and dark themes (`web/e2e/a11y.spec.ts`). Automated checks find only part of the
problems; screen-reader use has not been tested by a person.

## Signal chain

```
N_e = t_int · A_pix · Ω_eff · τ_opt · ∫ S(ν)/(h c ν) · [ τ_atm(ν,R)·L_surf(ν) + L_path(ν,R) ] dν  (+ optics self-emission, dark)
```

| Block | Module | Model |
|---|---|---|
| Surface-leaving radiance | `scene.py` | ε(λ)·B(T_s) + diffuse (1−ε)(E_sky+E_sun)/π + specular sky mirror (Schlick grazing boost) |
| Ground temperature | `scene.py` | 1-D heat conduction (27-node grid to ~2.6 m) forced by a full surface energy balance: net SW (Haurwitz clear sky × Kasten-Czeplak cloud), LW↓ (Brutsaert + cloud), sensible (log-law blended with free convection), latent (moisture availability β), spun up to a periodic cycle |
| Target temperature | `scene.py` | thin-skin lumped capacitance on the same forcing, plus optional internal heat; or fixed ΔT / absolute |
| Molecular atmosphere | `atmosphere.py` | Goody random-band + Curtis-Godson scaling on six AFGL profiles, with per-bin parameters fitted to **LBLRTM** (H₂O lines + continuum, CO₂/N₂O/CH₄/CO uniformly mixed, N₂ CIA, O₃) |
| Weather extinction | `propagation.py` | Kim aerosol/fog (visibility → λ⁻ᵠ), Marshall-Palmer rain (geometric optics), cloud layers; absorption vs scattering split |
| Path radiance | `propagation.py` | layer-by-layer emission (Kirchhoff) incl. aerosol absorption + single-scatter solar term (Henyey-Greenstein) |
| Sky / solar illumination | `performance.py` | slant-path sky radiance at 6 elevations, diffuse hemisphere (secant 5/3), solar transmittance to space |
| Turbulence | `propagation.py`/`optics.py` | Cn² profile → spherical-wave Fried r₀ → long-exposure turbulence MTF |
| Optics | `optics.py` | diffraction (analytic circular, FFT annular for obscured), Shannon WFE, jitter, smear, pixel aperture |
| Target sampling | `sensor.py` | rectangle ⊗ PSF/pixel aperture, sampled at every sub-pixel phase; peak-pixel target fraction |
| Detector | `detector.py` | QE(λ)×filter, shot (incl. optics self-emission), dark, read, quantisation, residual FPN (not reduced by frame averaging), auto integration time vs well fill |
| Performance | `performance.py`, `sensor.py` | SNR → Pd at a per-pixel Pfa (two-sided by default so cold targets detect), simplified TTP |

## Configuration
Everything is a YAML key with units in its name; unknown keys and out-of-range values are rejected (`config.py` is the schema).
`scenarios:` takes named override blocks so weather/time/scene cases are compared on one set of plots. Custom
spectral emissivity: add `scene.materials: {name: {csv: file.csv, albedo:…, k:…, rho_c:…, beta:…, z0:…}}` (CSV: `wavelength_um, emissivity`).

## Validation status (what is and isn't verified)
* **Atmospheric transmittance** vs *held-out* LBLRTM line-by-line paths (geometries not used in the fit; all six
  atmospheres, horizontal, slant, up-looking and air-to-air): per-band rms, worst case and whether each band met its
  target are in `docs/VALIDATION.md` and printed by `irsense validate`; no number is copied here.
* Unit tests cover Stefan-Boltzmann, Wien, solar constant, Kirchhoff limit in the saturated 4.3 µm band, Marshall-Palmer power law,
  Fried r₀ scaling, MTF limits, shot-noise limit, SEB periodicity and thermal-inertia ordering.
* **Not validated against field/flight data.** The surface energy balance and target thermal model are the largest uncertainty
  (±3–5 K is realistic), so absolute Pd is a trade-study number, not a prediction. Tune `materials`, `wind_ms`, `beta`, `skin_heat_capacity_j_m2k`
  to your own truth data first.

## Known limitations
* Molecular absorption is a *band model fitted to LBLRTM* (20 cm⁻¹), not line-by-line. Narrow-line features (laser lines, sub-20 cm⁻¹ filters) need LBLRTM itself. `scripts/build_lblrtm_data.py` and `scripts/fit_band_model.py` regenerate the fit; see `validity.py` for the validated envelope (sensor altitudes, path lengths, bands) and `docs/VALIDATION.md` for the numbers. The filter controls run 0.9–14 µm; the SWIR scene physics (single-scatter sunlight, airglow and moonlight, reflectance tables) is checked against closed forms, not against a reference code (docs/THEORY.md, docs/MATERIALS.md).
* Scattering: single-scatter solar path radiance only (no multiple scattering, no adjacency effect); clouds are gray slabs; fog is a shallow ground layer.
* `configs/uav_class_*.yaml` are generic small/medium/large UAV-class targets (not any named aircraft); every size, temperature and sensor in them is an assumption listed in the file header.
* A target can be airborne (`scene.target.altitude_agl_m`); the background behind it is the ground or the sky, whichever the line of sight meets. Its skin temperature, illumination and underside use ground-level weather and sky (flagged in the app); no airspeed heating.
* The target is a box with up to four distinguishable faces (own material, temperature offset) and one grey-body hot spot, seen at an aspect angle; no wings or rotors, no plume emission, and the face temperatures are inputs, not solved.
* Ground is a flat, horizontal, homogeneous Lambertian(+specular) surface; no terrain shading, canopy, or BRDF library. Target is a rectangle (no 3-D self-heating or shadowing).
* TTP is the simplified single-integral form with a user-supplied V50 (**the default is a placeholder**; use your program's task and calibration).
* Solar spectrum is the ASTM G173 extraterrestrial table to 4 µm (blackbody tail beyond); sky scatter is single-scatter only; emissivity tables are representative literature values, not measured spectra.
* Structured clutter is **off by default** (`scene.clutter_rms_fraction = 0`). When on, it is a parametric power-law field with user-set rms, correlation length and exponent, filtered by the system MTF and a local-mean subtraction (`docs/THEORY.md`). The numbers are illustrative, not measured for any scene. The false-alarm threshold stays Gaussian, and real clutter has heavier tails, so Pd stays optimistic. Sub-pixel/mixed-pixel statistics, edges and ground foreshortening are not modelled.

## Deploying on Render

The app is a single Python web service (the API, the WebSocket at `/api/stream` and the built frontend in `web/dist/`).

| Setting | Value |
|---|---|
| Runtime | Python |
| Branch | `main` (auto-deploy on commit) |
| Build command | `pip install -r requirements-lock.txt && pip install --no-deps -e ".[web]"` |
| Start command | `irsense serve --host 0.0.0.0 --port $PORT` |
| Environment variable | `PYTHON_VERSION=3.13.1` (must match the lockfile and `.github/workflows/ci.yml`) |

Set `PYTHON_VERSION` explicitly: without it Render uses its newest default Python (3.14 at the time of writing),
which is not the version the lockfile was tested on. No secrets are needed. After a deploy, check
`https://<service>.onrender.com/api/health`. On the free plan the service sleeps when idle, so the first request
after a pause is slow.

## Dependency management

- `pyproject.toml` declares loose lower bounds for the engine and the exact pins for the `web` and `dev` extras.
- `requirements-lock.txt` is the full pinned set that Render and CI install. It was generated and tested on
  **Python 3.13, Linux x86_64**; numpy 2.5, scipy 1.18 and contourpy 1.4 need Python 3.12 or newer, so use 3.13 for the lock.
- Every pin must be a version that exists on PyPI with a Linux x86_64 wheel. Never paste `pip freeze` output from a
  machine with locally built or patched packages (that is how a nonexistent `pillow==13.0.0.post1` once got in and broke Render).

To change a dependency:

```
python3.13 -m venv .venv && . .venv/bin/activate
pip install --only-binary=:all: -r requirements-lock.txt     # start from the current lock
pip install --only-binary=:all: <package>==<new version>      # change one thing
pip check && python -m pytest
pip freeze --exclude-editable                                  # copy into requirements-lock.txt (keep the header)
```

Then keep the `web`/`dev` extras in `pyproject.toml` in step, and push: CI installs the lockfile on a clean Ubuntu runner
with `--only-binary=:all:` and runs the tests, so a bad pin fails there before it reaches Render.
