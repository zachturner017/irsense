# irsense web app — plan

Living plan for turning `irsense` into an interactive teaching web app. Phases, gates and the
"decisions already made" come from the project prompt; this file records how they are carried out,
the measured numbers behind each choice, and every deviation with its reason.

## Phase 0 findings (recon on untouched code, 2026-12-11)

Container: 4 vCPU, Python 3.13.18, numpy 2.5.3, scipy 1.18.1. 19/19 physics tests pass (4.8 s).

| Step (example config, 24 ranges) | Time | Where it goes |
|---|---|---|
| `Scenario(cfg)` | 0.22–0.39 s | diurnal ground SEB 0.36 s (5,747 `solve_banded` calls, 23k flux evaluations), target skin 0.07 s, sky table + solar 0.08 s |
| `evaluate()` | 0.14–0.25 s | `peak_pixel_fraction` 0.165 s (2-D OTF evaluated on 128² grid × 5 wavelengths per range), `integrate_path` ~3.5 ms per range, `_illum_at` 860 `np.interp` calls per range |
| `irsense run` with sweeps | see Phase 1 report | ~170 `Scenario` constructions, each re-running the SEB |

Golden snapshots of all eight scenarios of the three example configs are in `tests/golden/`
(`scripts/make_golden.py`); `tests/test_golden.py` asserts 1e-6 relative agreement and passes on
the untouched code.

Things the code does that the plan must respect:

* `Scenario.__init__` registers custom CSV materials into the global `scene.MATERIALS` (side effect).
* The target height (`scene.target.height_m`) enters the path geometry (aim point at mid-height), so
  it belongs to the path-stage key, not only the sensor stage.
* The Fried parameter depends on the detector's effective wavelengths (`lam_s`), but only through
  r0 ∝ λ^(6/5); the path integral of Cn² does not. Splitting the two keeps detector edits out of the
  path stage.
* For photon detectors the smear integration time `t_est` equals the integration time `t`
  (both come from the same background rate); for thermal detectors it is 0.
* `format_px` and `thermal_time_constant_ms` are parsed and never used.

## Stack (confirmed)

| Layer | Choice | Notes |
|---|---|---|
| Physics | `irsense` (numpy, scipy) | stays the only implementation; no server imports (Pyodide-friendly) |
| Server | FastAPI + uvicorn, package `irsense_server` | separate top-level package so `irsense` never imports it; `irsense serve` imports it lazily |
| Frontend (Phase 2) | TypeScript, React, Vite → `web/dist/` (committed) | uPlot charts, SVG budget bars, canvas image; system fonts; KaTeX arrives with the Phase 3 explanations; no CDN |
| Tests | pytest; Playwright (Phase 2) | Chromium is pre-installed in the dev container |

## Module map

```
src/irsense/
  config.py      dataclasses + per-field control metadata (ctl()), control_schema() export, validation
  cache.py       thread-safe LRU StageCache, stable_hash(), cache stats / clear / disable
  engine.py      the four cached stages, Engine.evaluate(cfg, ranges, fidelity, cancel), headline metrics
  performance.py Scenario facade (same attributes and methods as before) built on engine stages
  provenance.py  model version, data-file hashes, config hash
  explain.py     per-plot equations, keys, functions, confidence tags (pure data)
  validity.py    amber notices outside the fitted / validated envelope
  attribution.py what-changed split by stage · uncertainty.py ensemble · sensitivity.py curves · guided.py scenarios
  bands.py       MWIR / LWIR band presets (illustrative detector-family values); SWIR listed, disabled
  (physics modules unchanged in their equations; hot loops made cheaper)
src/irsense_server/
  app.py         FastAPI app: /api/schema, /api/presets, /api/evaluate, WS /api/stream, /api/sweep, /api/export
  jobs.py        background sweep jobs with progress and a concurrency cap
web/
  src/           api.ts (types, latest-wins WebSocket client with flow control), schema.ts (key paths,
                 defaults, URL diff), Controls.tsx (rail generated from the schema), plots/*, App.tsx
  e2e/           Playwright suite (network to other hosts blocked)
  dist/          built frontend, served by irsense serve
tests/
  test_physics.py (19 original) · test_golden.py · test_cache.py · test_latency.py · test_schema.py · test_api.py
```

## Cache design

Four stages, each a pure function of the config values it reads. Each stage has its own LRU keyed
by `stable_hash` (SHA-256 of canonical JSON: sorted keys, `repr` floats, arrays as lists) of exactly
those values. Returned arrays are made read-only so a caller cannot corrupt a cached entry.

| Stage | Reads | Key excludes (so these edits skip it) | Output |
|---|---|---|---|
| 1 Thermal state | background / target material definitions, weather (air T, swing, RH, pressure, wind, cloud cover and base, wet), latitude, day of year, ground pressure, target thermal params | hour, band, optics, detector, visibility, rain *rate* (only rain > 0 matters), geometry | full 24 h `Diurnal` curves (ground and target cached separately) |
| 2 Atmosphere + illumination | atmosphere section (except wind, Cn²), site incl. hour, ground elevation, spectral grid bounds derived from the band | optics, detector, processing, target, geometry, Cn², wind | grid, profile, hydrometeors, sun position, sky table, E_sky, E_sun |
| 3 Path spectra | stage-2 key, platform geometry, target height, LOS azimuth, Cn², **one range** | optics, detector, processing, other ranges | depression, τ(ν), L_path(ν), Cn² path integral |
| 4 Sensor + detection | everything above + optics, detector, processing, target size/material | — (not cached; it is the cheap stage) | `Results` |

* Stage 3 is cached **per range**, so a range-sweep edit, a preview run and the following full run
  share entries.
* Changing the hour only indexes the cached 24 h curve (stage 1 hit) but re-runs stage 2 (sun, air
  temperature and humidity profile depend on the hour).
* Fidelity: `preview` evaluates every second range of the full grid plus the last point (≈12 of 24),
  so the full run on slider release reuses every preview path. If the full-fidelity thermal state is
  not cached yet, preview uses a relaxed spin-up (half the days); a cached full state is always
  preferred.
* Cancellation: `Engine.evaluate` takes a `cancel()` callable checked between stages and between
  ranges; the WebSocket handler uses it to drop superseded requests.

## Latency budgets and how they are tested

Budgets (laptop-class CPU): sensor/detection edits < 100 ms; weather, geometry and band edits
< 400 ms; thermal, site and material edits < 2 s. `tests/test_latency.py` warms the caches, applies a
representative edit of each class and asserts best-of-3 wall time < 2 × budget (the margin absorbs
slower CI machines). The Phase 1 report lists the measured numbers against the budget itself.

Humidity, air temperature, wind and cloud cover are "weather" controls but also drive the surface
energy balance, so they invalidate stage 1. Meeting 400 ms for them requires a faster SEB solver:
the tridiagonal system changes only in its surface node, so it is solved with a precomputed inverse
plus a Sherman–Morrison rank-1 correction, and the scalar flux code uses `math` instead of numpy
scalars. Same equations; agreement with the golden files is the check.

## Test plan

* Golden: three example configs, all scenarios, 1e-6 relative (`test_golden.py`).
* Cache equivalence: random perturbations of a base config evaluated through warm caches in random
  order must equal a cold, cache-disabled evaluation bit for bit (`test_cache.py`).
* Latency (`test_latency.py`), schema export and validation (`test_schema.py`), API incl. WebSocket
  supersede/cancel and validation errors (`test_api.py`).
* Hand-computable limits for new physics (thermal-detector time-constant MTF = 1/√2 at
  ν = 1/(2π v τ); FOV = 2 atan(N p / 2f)).
* Single-range detail: budget SNR equals the sweep's SNR at a grid range; charge, contrast and noise
  budgets close; per-µm spectra conserve the band integral; diurnal crossovers bracket a sign change.
* Browser (`web/e2e`, Playwright, Chromium): every request to a non-local host is aborted and fails
  the test; page errors fail the test. Covers load, conditional controls, invalid entry, URL round
  trip, pin overlay, band switch, band-edge drag, click-to-pick range, exports and YAML load, presets,
  and measures edit → plots-on-screen latency.

## Deviations from the prompt (with reasons)

1. **Branch.** The prompt asks for `webapp/phase-N` and pull requests, never pushing to `main`.
   After Phase 1 the owner chose to push directly to `main` instead (2026-12-11); work is committed
   on `claude/magical-allen-lv88r6` and fast-forwarded to `main`.
2. **Python version.** The container runs Python 3.13, not 3.12. `requires-python` stays `>=3.10`;
   nothing here uses 3.13-only features.
3. **Single-path interpolation (stage 3) deferred.** The prompt suggests integrating once along the
   longest path and interpolating. For the default `fixed_altitude` mode the depression angle changes
   with range, so every range is a different path anyway; for `fixed_depression` the existing per-range
   discretisation differs from a single long path by more than 1e-6. Per-range integration with a
   per-range cache meets the 400 ms budget, keeps `evaluate()` numerically unchanged, and lets preview
   and full runs share work, so interpolation is not used. Revisit if range grids grow past ~50 points.
4. **API and custom materials.** `scene.materials` entries name CSV files on the server's disk; the
   API rejects them (arbitrary file read). Uploaded spectra arrive with the CSV-upload work (Phase 2+).
5. **`thermal_time_constant_ms`** is wired, not deleted: for thermal detectors with a non-zero
   line-of-sight rate it adds the single-pole exponential-smear MTF (Holst). For photon detectors and
   for zero LOS rate it has no effect, which keeps the golden results unchanged.
6. **Scope: cooled photon imagers only (owner, 2026-12-11).** The web app models photon detectors:
   `detector.kind` is not a control and is forced to `photon`, thermal-detector controls are hidden,
   and the microbolometer preset is not offered. The engine keeps the thermal-detector code so the
   CLI and golden tests are unchanged. The Imaging|IRST switch is not shown; IRST stays Phase 6.
7. **Plot 1 is two stacked charts, not one dual-axis chart.** Pd and SNR share the range axis and a
   synchronised crosshair; two y-scales on one chart are easy to misread.
8. **Plot 4 shows temperatures and ΔT (target − background) over the day**, the driver of thermal
   contrast, rather than band radiance contrast per hour, which would re-run the atmosphere stage at
   every hour. The panel says so.
9. **The explanation drawer is Phase 3.** Each panel carries one or two sentences on how to read it.
10. **Swagger UI stays disabled** (it loads from a CDN); `/api/openapi.json` remains. Not vendored.

## Task list

- [x] Phase 0: read code, golden snapshots, profile, this plan
- [x] Phase 1: staged caches, vectorised sensor stage, schema export, API, dead fields wired → report (below)
- [x] Phase 2: web MVP (photon imager) → results below
- [x] Phase 3: teaching layer → results below
- [ ] Phase 4: atmosphere refit → report
- [ ] Phase 5: SWIR
- [ ] Phase 6: IRST
- [ ] Phase 7: hardening → report

## Phase 1 results (2026-12-11)

Gate: latency budgets met; cached equals uncached; golden tests pass. **Met.** 203 tests pass
(19 original physics, 3 golden, 5 cache, 3 latency, 156 schema, 9 API, 8 engine).

Latency, mwir_uav_baseline (24 ranges full, 13 preview), first evaluation after an edit with the
base config's stages warm, best of 3 distinct edits, this container (4 vCPU):

| Edit class (budget) | Edit | Preview | Full |
|---|---|---|---|
| Sensor (100 ms) | read noise / aperture / Pfa | 25 ms | 45 ms |
| Weather, geometry, band (400 ms) | visibility | 110 ms | 149 ms |
| | relative humidity (also re-runs the SEB) | 130 ms | 181 ms |
| | Cn² | 45 ms | 107 ms |
| | sensor altitude | 46 ms | 109 ms |
| | filter cut-off (new spectral grid) | 104 ms | 195 ms |
| | local hour | 112 ms | 175 ms |
| Thermal, site, material (2 s) | background material | 36 ms | 73 ms |
| | latitude | 132 ms | 211 ms |
| | target internal heat | 36 ms | 67 ms |

Other measured changes:

| Quantity | Before | After |
|---|---|---|
| Cold `Scenario(cfg)` + `evaluate()` (24 ranges) | 0.51 s | 0.22 s |
| Ground SEB diurnal spin-up | 0.19 s | 0.02 s (same answer to 4×10⁻¹¹ K) |
| `irsense run configs/mwir_uav_baseline.yaml` with sweeps | 62 s | 12.9 s |
| Scenario CSVs from that run | — | byte-identical; sensitivity tornado within 5×10⁻¹³ relative |

What changed in the engine, beyond staging: the SEB solve (Sherman–Morrison, scalar `math` flux),
the peak-pixel OTF evaluated once per distinct radius with separable sinc factors in 1-D, and the
detector noise model and integration time vectorised over range. `format_px` now produces FOV and
FPA size (`fom`); `thermal_time_constant_ms` drives an exponential-smear MTF for thermal detectors
under a LOS rate (`docs/THEORY.md`).

Found while doing this, not yet acted on:

* FastAPI 0.167 depends on `opentelemetry-api`. It is a no-op without an SDK and exporter; a test
  fails if either is ever installed.
* FastAPI's `/docs` and `/redoc` pages load from a CDN, so they are disabled; `/api/openapi.json`
  remains. Vendoring Swagger UI is possible in Phase 2 if it is wanted.
* Presets are read from the repository's `configs/` folder (or `IRSENSE_PRESETS_DIR`). A wheel
  install has no `configs/`; packaging the presets is deferred to Phase 7 (owner agreed).
* `irsense init` also reads `configs/` relative to the source tree (pre-existing).

## Phase 2 results (2026-12-11)

Delivered: the browser app in `web/` (controls generated from the schema, plots 1–7, preview then
full fidelity over one WebSocket, URL state, pin and overlay, MWIR/LWIR switch, CSV/YAML/PNG export,
YAML load, offline build in `web/dist/`), `POST /api/import/yaml`, `detail` and diurnal data in
`/api/evaluate` and the stream, and `THIRD_PARTY.md`.

Gate: the Playwright suite is green with every non-local request blocked (10 tests);
211 Python tests pass.

Measured latency, edit → updated plots painted in Chromium, default config (24 ranges full,
13 preview), median of 6 edits per row, caches warm from earlier edits, server and browser on the
same 4-vCPU container (2026-12-11):

| Edit (budget) | Key | Preview on screen | Full on screen (max) |
|---|---|---|---|
| Sensor (100 ms) | aperture | 120 ms | 252 ms (398) |
| Detection (100 ms) | Pfa | 120 ms | 256 ms (284) |
| Weather (400 ms) | relative humidity | 145 ms | 333 ms (414) |
| Geometry (400 ms) | sensor altitude | 229 ms | 429 ms (510) |
| Time of day (400 ms) | local hour | 162 ms | 376 ms (401) |
| Target (100 ms) | target length | 180 ms | 319 ms (477) |
| Material (2 s) | target material | 144 ms | 328 ms (413) |

Drag: 40 slider steps in 1.4 s showed 9 preview updates during the drag; the full result was on
screen 0.52 s after the last step. Updating all nine charts, the budget bars and the image after a
result arrives took at most 11–26 ms per run (React render plus uPlot `setData`): at or just over one
60 Hz frame. Runs on this
container vary by about ±30 %.

Against the budgets: sensor and detection edits miss 100 ms end to end. They reach the screen in
about 120 ms, of which about 50–80 ms is stage 4 and 25–40 ms is the single-range detail (spectra,
budget, MTF, ensquared energy, image). The Phase 1 table was measured when this container was
faster: the Phase 1 commit and the current code, run side by side now with `tests/test_latency.py`,
both take 53–99 ms for sensor previews and 100–170 ms for full runs. So the engine did not regress;
the machine is slower. The weather, geometry and thermal budgets are met.

Found and fixed while measuring:

* A preview's detail and diurnal plots ran the full-fidelity thermal spin-up. `compute()` now
  resolves stages 1–2 once at the requested fidelity and shares them (test added).
* With latest-wins alone, a continuous drag showed no previews: each edit cancelled the one before.
  The client now keeps one request awaiting its first reply and holds the newest edit until then.
* The diurnal curves are cached on their inputs (changing the hour only moves the marker).

Not done in Phase 2: the explanation drawer (Phase 3); a heatmap plot (not needed by plots 1–7);
CSV upload of material spectra (the API still refuses server file paths); SWIR (Phase 5).

Decisions needed:

* Sensor-edit budget: accept about 120 ms end to end on this hardware, or spend effort to get under
  100 ms. Options: a cheaper drag-preview grid (every fourth range); caching the ensquared-energy
  and MTF panels on their own inputs; sending detail only with the full pass.
* Vendor Swagger UI, or keep only `/api/openapi.json`.

## Phase 3 results (2026-12-11)

Built (all photon-imager scope; modules named in `docs/THEORY.md` and the README):

| Item | Where | Check |
|---|---|---|
| Explainer drawer for all 7 plots, confidence tags | `explain.py`, `/api/explain`, `web/src/Explain.tsx` | `test_explain.py`: keys exist in the schema, functions import, LOWTRAN7 numbers come from `run_validation` |
| Validity envelope (amber), saturation notice, red = refused | `validity.py` | `test_validity.py`; bounds read from the data files |
| What-changed chip | `attribution.py` | rebuilt SNR equals the engine's (1e-12); Pfa case hand-computed |
| Sensitivity sparklines | `sensitivity.py`, `/api/sensitivity` | direction tests (aperture, visibility); invalid points skipped |
| Uncertainty envelope | `uncertainty.py`, `engine.Perturbation` | zero perturbation bit-identical; r0 scales as s^(−3/5); zero spans collapse |
| 7 guided scenarios | `guided.py` | `test_scenarios.py`: every claim, no step saturates |

Gate "scenario assertions pass; every plot has an explainer": met (`test_scenarios.py`, and the e2e
test opens all seven drawers and checks the equations render).

Decisions made along the way:

* KaTeX 0.19.1 (MIT) is bundled as a lazy chunk with woff2 fonts only (Vite is told never to inline fonts,
  because the CSP forbids `data:` fonts).
* Background work (attribution, ensemble) starts only after 0.3 s without an edit and is cancelled by the
  next one. Sensitivity curves wait 1.5 s, run one job at a time on their own slot and are replaced by a
  newer request; old curves stay dimmed until replaced. Paired latency runs with attribution on and off were
  within run-to-run noise (sensor-edit preview about 140–180 ms on this machine, up from the 120 ms of
  Phase 2 because the machine is busier, as with the Phase 1 recheck).
* Scenarios were verified in the model before being written; two first drafts were dropped or changed:
  a turbulence claim at 3 km altitude (no effect: the turbulence integral is weighted to the receiver end,
  so a high sensor sees almost none) became a near-ground path, flagged amber as outside the validated
  altitudes; the LWIR steps first over-filled the well, which led to the saturation notice.

Not done: the sensitivity curves use preview fidelity and a 2–250 km sweep, so they show direction and
relative size only; unit toggles (K/°C, km/nmi, W/photons), the A/B split view and the band shootout from the
web-app section of the prompt are not built (not in the Phase 3 list); no explicit "explain" for the validity
chip's red state beyond the existing refusal on the control.

## Risks

| Risk | Mitigation |
|---|---|
| A transitive dependency adds runtime network access | `requirements-lock.txt` pins the full set; telemetry-exporter guard test; Playwright suite blocks and fails on any non-local request; CSP `default-src 'self'` |
| Committed `web/dist/` drifts from `web/src/` | rebuild with `npm run build` in the same commit as any frontend change; the e2e suite runs against `dist/` |
| Faster SEB solver drifts from golden values | Same equations; golden test at 1e-6; keep the old solver reachable for a direct comparison test |
| Latency tests flaky on shared CI | best-of-3 timing, 2× margin, warm-up run first |
| Unbounded memory in caches | fixed LRU sizes per stage (stage 3 entries ~14 KB each) |
| Thread safety under concurrent WebSocket clients | one lock per cache; stages are pure, duplicate computation is harmless |
| SWIR / IRST need geometry the band model was not fitted for | validity envelope + gates in Phases 4–6 |
