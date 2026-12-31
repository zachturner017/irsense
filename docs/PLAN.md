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
  bands.py       SWIR / eSWIR / MWIR / LWIR band presets (illustrative detector-family values)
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
2. **Python version.** The container runs Python 3.13, not 3.12. `requires-python` was `>=3.10` here and became `>=3.12` in Phase 7 (owner decision, to match the lockfile);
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

### Wyrmsight slice one (from `docs/WYRMSIGHT_GAME_DESIGN.md` and `docs/WYRMSIGHT_TECHNICAL_DESIGN.md`)

The technical doc is authoritative for modules, data formats, APIs and tests; where the two docs or the code disagree,
the choice and its reason are recorded here.

W1. **Doc location.** The brief names `docs/wyrmsight/`; the two design docs are in `docs/`. They stay where they are.
W2. **Data paths.** The game doc puts campaign data at `src/irsense/wyrmsight/campaign/` and `wyrmsight/lexicon.yaml`;
    the technical doc at `src/irsense/wyrmsight/data/`. The technical doc's layout is used.
W3. **Layering vs the CLI.** `irsense wyrmsight ...` must be dispatched from `irsense/cli.py`, which lives in the engine
    package. `cli.py` is an entry point, not physics: it imports `irsense.wyrmsight` lazily inside the command, as
    `serve` imports `irsense_server`, and the layering test exempts it by name (and only it).
W4. **`band` is a preset, not a schema key.** A choice applies the full `bands.BAND_PRESETS` overrides (band and
    detector). Unlocked entries are either `{key: <schema key>}` or `{preset: band, choices: [...]}`; the content test
    checks schema keys against the page schema and preset choices against `BAND_PRESETS`. The draft's
    `must_fail: [{band: SWIR}]` lies outside its own `choices: [MWIR, LWIR]`; must-fail designs must be legal moves
    (inside the unlocked choices and limits), so they fail on physics, not on the key check. The loader enforces that.
W5. **Validity gate (task 4).** `irst.evaluate` always appends amber "assumption" notices (clutter, Gaussian tail,
    grey-body source), so "any amber notice fails the step" would fail every IRST puzzle. The gate will use only the
    envelope notices (`validity.check` output carried through `irst._irst_notices`), not the standing assumption tags.
W6. **Config hash.** `provenance.provenance()` takes the imager `Config`; for the IRST page the server passes
    `irst.to_imager_config(cfg)`, whose hash ignores IRST-only keys (source, detection, scan, clutter, background).
    Ledger entries hash the page config itself (`cache.stable_hash(cfg.to_dict())`).
W7. **No crossover on the IRST page.** The IRST source is a grey body at a fixed temperature, so the hour changes only
    sun, sky and air profile, never the source's temperature. The draft schema example (`ch1-p3-dusk-band`, noon vs
    dusk on the IRST page) cannot show a crossover; slice puzzle 1.3 uses the imager page as the game doc's table says.
W8. **No IRST explainers.** `explain.EXPLAINERS` covers the imager plots only (`contrast_vs_time` in the draft is not a
    key; `diurnal` is). IRST puzzles carry no `debrief.explain` keys until IRST explainers exist.
W9. **Band changes are not separable.** `attribution.attribute` cannot swap stages across a band change (different
    spectral grids) and reports only the total; band-choice debriefs (1.2, 2.1, the Chapter 1 Proving) will show the
    total only. The redeploy request (atmosphere change at a fixed band) does separate.
W10. **Requirement vocabulary.** The technical doc's requirements are absolute (`metric op value`). "Higher range of the
    two bands" (1.2) is expressed as an absolute threshold that `solve` places between the bands; estimate puzzles
    (1.1, 2.2) and the hour window (1.3) get an `answer` block (engine metric, tolerance) that the draft lacks.
W11. **No economy in slice one.** The judge's thrift stars need `economy.py`, which no slice-one task builds, and none
    of the slice's unlocked keys (band, hour, altitude) has a SWaP-C price. `stars.thrift` is optional and omitted.
W12. **Decision identity.** Puzzles 1.2, 2.1 and the Chapter 1 Proving all unlock `band`. A ledger decision is
    identified by its puzzle id; `locks` names the keys or presets that decision fixes.
W13. **When the redeploy request fires.** The game doc fires it "as Chapter 2 opens" and judges it against the
    Chapter 2 Proving, which has not been played yet; the technical doc re-runs only passed Provings. Reading used: the
    request fires on the Chapter 1 Proving lock, adds a Steaming South step to that Proving and re-runs it (task 6).
W14. **Fog needs a low path.** At the default IRST geometry (sensor and source at 8 km) the path never enters a 200 m
    ground fog layer, so puzzle 2.2 sets a near-ground base geometry.
W15. **Condition and breed inputs.** Region atmospheres and breed signatures are inputs, not results. They live in
    `data/regions.yaml` (new; reuses the guided scenarios' tropical and subarctic values) and `data/breeds.yaml`, and
    puzzles name them with `use:`. Breed numbers are the game doc's illustrative values. The imager-page drake keeps the
    imager's thermal model (no fixed skin temperature), since puzzle 1.3 needs its temperature to cross the rock's.
W16. **Placeholders.** Every requirement value, star threshold, tolerance and reference answer not yet set by
    `solve`/`freeze` is the literal `PLACEHOLDER`. `check` lists them as warnings; the judge and the fairness tests
    (tasks 4 and 5) refuse to grade a placeholder.
W17. **Ledger entries store the design as well as the diff.** The technical doc's entry has only `diff`. An entry
    also keeps `design` (what the player chose, e.g. `{band: LWIR}`), because a reopened puzzle is pre-filled with its
    old answer and a share link must re-validate each move; `diff` is derived from it (the puzzle's `locks` only, a
    band expanded to its whole preset) and `validate` refuses a ledger whose diff does not match its design.
W18. **Share link compression.** The technical doc says "a compressed diff in the URL, like the explorer's share link";
    the explorer's link is base64url JSON without compression (`web/src/schema.ts`). The ledger link is compressed:
    raw deflate (what the browser's built-in `DecompressionStream('deflate-raw')` reads, no library) then base64url,
    prefixed `w1.`.
W19. **Shared settings between pages.** The technical doc names band, atmosphere, optics and detector as the shared
    sections. Only those are copied, and only keys the other page offers (so `detector.kind` and the imager's surface
    weather never reach the IRST page); geometry, site and the targets stay per page.
W20. **IRST attribution stages.** The technical doc lists six (source intensity, transmission, path radiance, blur,
    sensor and noise, threshold). The IRST split has seven: clutter is its own stage, because on the IRST page it is a
    first-class input (rms, correlation, cloud edges) and folding it into "sensor" would hide it; and "path radiance" is
    named "background", because behind a point source the background *is* path radiance (sky), or a surface or cloud seen
    through its own path, and the two cannot be separated.
W21. **IRST attribution is not exposed on the IRST page yet.** The technical doc says it should be usable from the IRST
    page too. The function is general (`irst_attribution.attribute(old, new)`), but no endpoint or chip was added: the
    brief keeps existing views unchanged in slice one. A `POST /api/irst/attribute` can come with task 7 if wanted.
W22. **The default IRST geometry is outside the validity envelope.** With the sensor and source both at 8 km and the
    sweep to 200 km, `validity.check` (renamed for the IRST page) gives two envelope notices: the level path is checked
    as a slant path at 0° (validated 2.5–68.8°) and the sweep passes the longest validated path (194.8 km). The judge's
    gate (W5) therefore fails any requirement step at the defaults. Content must put requirement steps inside the
    envelope (a test geometry with the sensor at 9 km, the source at 3 km and the sweep to 150 km passes); whether a
    level air-to-air path should count as validated is a `validity.py` question, left alone because the engine does
    not change for the game. Decide in task 5.
W23. **MVP order (owner, 2026-12-12).** After task 3 the owner asked for an MVP with puzzle 1.1 playable. Tasks 4, 7 and 8
    were built only as far as 1.1 needs (judge core, four endpoints, a minimal view); solve/freeze (task 5) was not
    needed for 1.1, whose only number is the design doc's 25 % tolerance and whose answers are computed by the engine at
    grading time. Additions the docs lack: `predict.resolve` (the engine decides which prediction was right:
    `largest_answer` for 1.1); a failed estimate shows only which way each answer is off, and the engine's number and
    working appear once every answer is within tolerance, so a retry is still an estimate; insight stars are a game rule
    (one for finishing, one for a right prediction, one for using no hints); `POST /lock` grades the design again instead
    of trusting a verdict sent by the browser and takes the save, not a pre-built entry.
W24. **Not in the MVP view.** The Lens toggle, plots, the `Controls` `allowKeys` prop, save-file upload and the share
    link in the UI are not built yet (1.1 has no controls or plots). The view is reached only at `/?view=wyrmsight`: no
    link was added to the imager or IRST top bars, so existing views are unchanged.
W25. **Teaching principles and the Prologue (Zach, 2026-12-13) arrive after the design docs.** The docs have no
    `teaches`/`needs`/`support` fields, no lessons, no Prologue and a free-text hint list. These are added as tasks T1–T3
    below, before task 5, so that `solve`/`freeze` also freezes the numbers lessons and worked examples show.
W26. **The Prologue has no Proving and grades nothing.** The loader rule "a chapter has exactly one Proving, and it comes
    last" exempts a chapter marked `prologue: true`. Steps 0.2 and 0.3 use the puzzle schema (type `estimate`) with
    `graded: false`: the engine checks the answer and shows the working, but there are no stars and no ledger lock.
    Step 0.1 is the new `lesson` content type.
W27. **Step 0.3 adds slices for the 250 K cold stone, not the drake.** If 0.3 used the drake at 305 K in 3–5 µm and
    8–12 µm it would hand the player puzzle 1.1's answer. The method is the same; the numbers differ. Peak wavelengths
    and slice tables come from the engine's Planck function (no typed-in constants beyond those in `irsense`).
W28. **A wrong answer now shows the working (principle 7), which changes W23.** Under W23 a failed estimate showed only
    "too high/too low". Now a failed estimate offers the working step by step; opening it counts as using the whole hint
    ladder (no "no hints" insight star), so the star still rewards working it out unaided.
W29. **Lessons for every new idea in Chapters 1–2 (principle 6).** The docs introduce crossover, atmospheric absorption,
    haze and path length inside the puzzles. Each gets a short lesson before its first puzzle. The Prologue and 1.1 get
    finished text in T1–T3; the other lessons get draft text there and are polished in task 10's story pass.
W30. **Prologue answer tolerances are game rules.** Steps 0.2 and 0.3 accept answers within 5 % of the engine's value.
    That is not an engine number: it lets a player use b rounded to 2898 µm·K, or round a slice sum, and still match.
    The steps are ungraded, so the tolerance decides only whether the working is shown as confirmation or correction.
W31. **Prologue progress is kept beside the save, not in it.** The save format is unchanged (still version 1): the
    Prologue makes no ledger decisions, so its step and "done" flag live in browser storage (`wyrmsight.prologue.v1`).
    A downloaded save therefore does not carry Prologue progress; a player loading a save on a new browser sees the
    Prologue again and can skip it. The lesson's explorable spectrum hides the exact peaks and band shares of the three
    story bodies, and its temperature slider moves in 30 K steps that skip 250, 305 and 1500 K, so the plot cannot be
    used to read off the answers to 0.2, 0.3 or 1.1; a body the player adds shows every number.
W32. **How freeze picks a requirement value: authoring rules in each puzzle's `solve:` block.** The tech doc says to
    "choose a requirement that leaves a real decision" but gives no rule. Three rules, each turning engine numbers
    into a value without a typed-in result:
    - `split` (choice puzzles): the geometric mean of the best and second-best worst-step values, to 3 significant
      figures. It is refused when they are within 5 %.
    - `at` (2.3): the worst-step value at an authored design (6 km), rounded down. The reference solution is the
      lowest passing sweep value and the must-fail design is the next one down.
    - `reference` (Second Proving): the reference ledger's worst-step value, rounded down to 2 significant figures.
    The 5 % split floor and the sig-fig rounding are game rules. Geometry, the glass and haze (in the new
    `settings.yaml`, used as `setting:<id>`) are authoring inputs. Each frozen puzzle records `frozen_with: <model
    version>`.
W33. **Chapter 1's band choices are judged on the imager page (Zach's decision, 2026-12-13).** The game doc puts 1.2 and
    the First Proving on the IRST page. There the drake is a fixed 305 K point, so noon and dusk give the same reach,
    and MWIR and LWIR tie (34.3 vs 34.4 km inside the envelope): no decision. On the imager page the drake's skin
    warms and cools. At noon MWIR sees further than LWIR (beyond 60 km vs 51.9 km), although LWIR holds more of the
    drake's glow (1.1): "brightest is not best" holds. At dusk LWIR holds (17.9 vs 8.6 km), so the Proving's worst
    case picks LWIR. The game doc's "clear sky at noon" is now "the grassland below at noon": sky backgrounds look up,
    outside the envelope's depression angles. Margin stars are not used in slice one (`stars` removed from every
    puzzle). Each puzzle has one free decision, so margin cannot reward anything the player chose. They return
    with the economy.
W34. **Crossover-hour answers (1.3) are a game rule.** An interval passes when it holds one of the engine's crossover
    hours (`engine.diurnal`), give or take 0.5 h, and is at most 3 h wide. The prediction resolves with a new
    `nearest_hour` rule: dawn 06:00, midday 12:00, dusk 18:00, midnight 00:00 are content labels. Each crossing (06:06
    and 17:17 on the concrete stand-in) makes its nearest label right, so both dawn and dusk are right.
W35. **Band and detector stay per page.** The ledger copied band, atmosphere, optics and detector between pages. With
    Chapter 1 on the imager page (W33), the reference path locks LWIR there and then MWIR on the IRST page in 2.1, so
    the shared band turned the First Proving to MWIR and failed it at dusk (8.6 km against 12.4): every player who
    chose well would get an unfixable change request. A band preset sets the whole detector block, so sharing the
    detector without the band would split a preset. Reading used: the watchtower glass (imager) and the patrol glass
    (IRST) are two instruments; only atmosphere and optics carry across. The Second Proving's `depends_on` is now
    2.1 and 2.3 (the patrol glow-colour and altitude). Frozen values are unchanged (the fairness tests re-solve them).
W36. **How requests are keyed and fired.** The ledger is the only state: a scripted request has fired once its
    `on_lock` puzzle is locked, so the steps it adds are a function of the ledger, and `/judge` adds them too. It
    reports only on the first lock of that puzzle, not on a re-lock. A design-driven request is named
    `design:<proving>` and may reopen any graded decision, including one locked after the Proving (the one that broke
    it usually is). Candidates whose every sweep value leaves the Proving's design unchanged (a key the Proving sets
    itself, such as 1.2's band under the First Proving's band) are dropped, because reopening them cannot help.
W37. **Where the loop ends.** After the reopen limits, the request offers the reference designs of the exhausted
    decisions (`offer_reference`, `insight_cost: true`; the cost itself waits for the economy rules, task 4). If those
    are already in place the request is `waived`: reported, nothing reopened. The technical doc stops at the offer,
    which could loop when the reference itself fails under a request's new steps.
W38. **Previews run at full fidelity, and both pages preview through `POST /preview`.** The technical doc asks for a
    reduced "preview fidelity" and streams imager puzzles through `WS /api/stream`. The imager engine does have a
    `fidelity="preview"` mode (corrected in task 10; the first wording said it had none), but once the caches are warm
    a full preview takes 0.08–0.4 s, inside the 1 s budget, and a full preview shows exactly the numbers the verdict
    will use. The WebSocket streams the explorer's own config, not a puzzle's merged design.
W39. **Puzzles graded on slate answers are not regraded.** The save keeps each entry's design, prediction and result
    but not the player's numbers, so 1.1, 1.3 and 2.2 cannot be judged again. The regrade report lists them as skipped.
    Keeping the answers in the entry would fix this (a save-format change, best done with task 9).
W40. **Chapter 1's choice predictions resolve from the frozen reference.** 1.2 and the First Proving had no `resolve`, so
    a right prediction earned nothing. New rule `reference_choice: <control>`: the right choice is the reference
    design's value for that control, which solve's split rule made the one choice that passes. No extra engine runs.
W41. **The right prediction stays hidden until the estimate holds.** The verdict's `prediction.answer` is withheld
    while slate answers are still wrong (unless the working was asked for), so a failed 1.1 or 1.3 no longer gives the
    answer away (the open question from task T3). `correct` is still reported.
W42. **The view, not the technical doc's panel list.** Task 8 builds what Chapter 1 needs: the design bench (preset
    choices as radio buttons, numeric keys as sliders within the puzzle limits), a preview (reach per step, SNR
    against range, and the day's temperatures on the imager page), the debrief with "why the reach changes between
    steps" (new `POST /attribution`: first step against each later step, because a band swap cannot be split by
    stage), the change-request panel, the chapter end and the Lens toggle. `Controls` with `allowKeys` (reusing the
    explorer's control panel) is not used: two control kinds did not justify coupling the game to the explorer's
    panel. The imager SNR is signed (below zero the drake shows darker than its background); the plot shows its size
    and says so.
W43. **Saves gain two optional fields, still format 1.** A ledger entry keeps the slate `answers` that passed (closes
    W39 for new saves), and `position.draft` keeps the puzzle in progress (phase, prediction, design, slate, hints).
    Both are optional, so every existing save still loads and needs no migration. A save written now will not load in
    a build from before task 9, which would refuse the unknown entry field; nobody runs such a build outside this branch.
    The verdict itself is not saved: a reload mid-debrief returns to the design, and one test-fire gives it back.
W44. **The first-call cost is hidden by a chapter warm-up, not by background ranking.** The only budget miss was the
    first engine call after start-up (2.8 s). `POST /warm {chapter}` evaluates the chapter's puzzles at their
    reference designs while the player reads the brief (about 3 s for Chapter 1). The request ranking stays inline:
    with the memo it adds well under a second in slice one, so the background sweep job the doc describes is not
    needed yet.
W45. **Lexicon: the hour control is "Hour of the day".** The lexicon tied "The crossing hour" (thermal crossover) to
    `site.local_hour`, so 1.3's slider read "The crossing hour": a hint, and wrong (the slider is the clock). The
    crossover is now a concept entry, and the key's guild term is "Hour of the day".

W46. **`predict: none` earns the prediction star.** UX item 2 adds `predict: none` for puzzles that are a pure
    calculation. The insight star rule (finish, right prediction, no hints) would cap such a puzzle at two stars for
    nothing the player did, so its prediction star counts as earned. Item 4 revisits stars as a whole. Valley Fog
    (2.2) is the one puzzle moved to `predict: none`: its number prediction asked for the very quantity its answer
    asks for.

W47. **A right prediction is not confirmed before the estimate holds.** W41 hid the engine's choice after a wrong
    prediction. The debrief still printed "(right)" after a right one, which gave the answer away as well (the open
    question from task 10). Until the estimate holds, the debrief now says the answer shows later, either way.

W48. **Learning chapters: hints and the working are free.** In the Prologue and in chapters marked `learning: true`
    (Chapter 1), asking for hints or the working does not cost the no-hints star, and no margin stars are given.
    This is UX item 4, which overrides the cost from W28. The judge still asks for the whole hint ladder before
    showing the working, but in a learning chapter that costs nothing. A note before 1.1 explains the stars once, and
    a second note before 2.1 says that hints count from Chapter 2 on.

W49. **The empty-ledger note does not say "you can reopen it later".** The UX brief suggested that wording, but a
    player cannot reopen a locked decision. The guild reopens one through a later request (W11, task 6). The note
    reads: "No decisions locked yet. Each decision you lock is recorded here with your reason. If a later request
    changes what is needed, the guild reopens it for you."

W50. **The ledger is off the screen (Zach's playtest, 2026-12-13).** It repeated the prediction and the choice. The
    ledger stays in the save, where it drives grading, replay, change requests and the trade study, but the game no
    longer shows a ledger panel and no longer asks for a reason at lock. The lock sends the prediction's reason, which
    may be empty, so `/lock` accepts a missing rationale. A change request that reopens a choice now says what you chose
    there. This replaces W49, whose empty-ledger note is gone.

W51. **Three prediction resolves decided by running the engine on the design.** Chapter 2's predictions had no
    resolve, so a right prediction never earned its star and the debrief said only "See the result above". The new
    kinds are:
    - `best_at_step`: the control choice with the longest reach at a named step. A winner counts only when its worst
      case beats every other choice's best case.
    - `trend`: for a direction prediction, the reach at the control's lowest and highest allowed values.
      `same_within` is a game rule for "about the same", 5 % in 2.3.
    - `verdict`: whether the design under test holds.
    The loader checks each kind against the unlocked controls and steps.

W52. **2.1 asks a different question.** The old prompt, "Will the glow-colour that wins in the Steaming South also
    hold the reach in the Frostmarch?", was yes for either glow-colour. The engine gives MWIR 51.7 km and LWIR beyond
    55 km against 22.7 km there. The new prompt is "Which glow-colour will reach further in the dry, cold Frostmarch?".
    The engine answers LWIR, although MWIR is the one that passes in the Steaming South: the best band depends on
    the air. Superseded by W62.

W53. **Chapter lessons are shown in the game.** Chapter 1's and Chapter 2's lessons (`before:` a puzzle) were served
    by the API but never shown, which broke "a lesson before a new idea". Each one now stands before its puzzle until
    read. Which lessons have been read is kept beside the save, like the Prologue's progress (W31). Start over clears
    it, and the brief has "Read the lesson again".

## Task list

- [x] Phase 0: read code, golden snapshots, profile, this plan
- [x] Phase 1: staged caches, vectorised sensor stage, schema export, API, dead fields wired → report (below)
- [x] Phase 2: web MVP (photon imager) → results below
- [x] Phase 3: teaching layer → results below
- [x] Phase 4: atmosphere refit against LBLRTM → report (below)
- [x] Phase 5: SWIR → results below (enabled; see what is and is not compared)
- [x] Phase 6: IRST (narrowed scope: generic point source; see "IRST page, second slice")
- [x] Phase 7: hardening → report (below)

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

## Phase 4 plan: atmosphere refit against LBLRTM (written 2026-12-11; done 2026-12-12, report below)

**Deviation from the prompt (decided with the user).** The prompt trains and validates against LOWTRAN7.
LOWTRAN7 is itself a 20 cm⁻¹ band model, so fitting to it caps accuracy at its own. Phase 4 uses
**LBLRTM** (line-by-line, AER) with the AER line file and MT_CKD continuum as the reference instead.
The prompt's targets and gate stay: held-out rms per band ≤ 0.02 (SWIR and MWIR windows), ≤ 0.03 (LWIR),
over 0.9–14 µm, sensor altitude 0–15 km, paths to 200 km. The 198 LOWTRAN7 held-out paths stay in the
repo as a regression check (`lowtran_validation.npz`), so the Phase 0 numbers (0.010 MWIR, 0.015 LWIR)
remain comparable. The old LOWTRAN7 data and script are kept; the new reference is additive.

**Not verified yet (step 0 settles each before anything depends on it).**

* LBLRTM, LNFL, the AER line file and MT_CKD are public AER-RC repositories on GitHub. This session
  cannot read them until they are attached with `add_repo` (read access): `AER-RC/LBLRTM`, `LNFL`,
  `AER_Line_File`, `MT_CKD_H2O`, `MT_CKD` (and `cross-sections` if the heavy-molecule cross sections
  matter in LWIR). Their licences and the line file's HITRAN provenance must be read and recorded.
* `gfortran`, `gcc` and `make` are installed here (4 cores, 60 GB free), so a build should work.
* LBLRTM run time per path over 700–11,200 cm⁻¹ is unknown. Step 1 measures it; the size of the
  training set in step 3 follows from it.
* What is shipped must be our fitted coefficients and a validation table of transmittances, not the line
  data. Whether a table of LBLRTM-computed band-mean transmittances is redistributable under the HITRAN
  terms is to be read from the licence, not assumed.

**Step 0 result (2026-12-11).** User approved the sources. Facts found, not assumed:

* The AER repositories do not contain the line file; it is Zenodo record 18881607 (aer_v_3.9, 406 MB).
  `zenodo.org` was refused by the session network, so a personal `irsense` environment allowing it was
  created. Downloaded size matches the record (405,878,572 bytes).
* `aer_rt_utils` is a submodule the plain clone leaves empty; it was cloned separately and linked.
* gfortran 13 rejects LNFL's type-mismatched BUFOUT calls; a wrapper adding `-fallow-argument-mismatch`
  builds both. LBLRTM builds as `linuxGNUdbl`, LNFL only as `linuxGNUsgl` (its own check).
  netCDF-Fortran (apt `libnetcdff-dev`) is needed for the MT_CKD continuum file.
* There is no shipped example run, so the plan's "reproduces the shipped example" gate is replaced by:
  LNFL on 675-11225 cm-1, molecules 1-7, takes 20 s (1,582,616 lines); LBLRTM runs a 10 km horizontal
  US-standard path at 3 km over 2000-3333 cm-1 in 0.5 s. Physical checks passed: the amounts are
  5.998e16 x 10 km H2O, the 4.3 um CO2 band is opaque (T = 0), 3.85 um window T = 0.91, 3.1-3.3 um T = 0.2.
  The independent check against the LOWTRAN7 cases is step 1.
* The TAPE12 binary output is optical depth in double precision (T = exp(-tau)); the panel format
  was decoded by inspection and will be checked against a single-line analytic case in step 1.
* Single path timing is far below the plan's worry; 0.9-14 um at full resolution still has to be measured.

**Step 1 result.** `scripts/lblrtm/lblio.py` (TAPE5 writer, TAPE12 reader, windowed runs, 20 cm^-1 boxcar
means) with tests. LBLRTM allows at most 2020 cm^-1 per run, so spectra are run in 1000 cm^-1 windows.
Checks passed: reader round trip; mean of T (not of tau) in a bin; horizontal tau additive in range;
a 1 m path is transparent; one isolated CO line integrates to S(T)·N within 0.2 % (S = 1e-19, N from
LBLRTM's own log). The LOWTRAN7 comparison (198 paths) was started in the background; its numbers go
in the Phase 4 report, not here.

**Step 2 result: case design (`scripts/lblrtm/cases.py`, generator `scripts/build_lblrtm_data.py`).**

| Set | Cases | Content |
|---|---|---|
| train | 1020 | 6 atmospheres x [horizontal 9 alt x 7 range (0.3-200 km); slant to ground 7 alt x 6 depressions; air-to-air 4 x 4 altitudes x 4 ranges (10-200 km); up to space 3 x 3] |
| val | 576 | same classes on a different grid (no altitude, range or angle shared with train) |
| val_perturbed | 72 | random geometry, surface T offset +-12 K and surface RH 0.1-1.0 through the engine's own `Profile.from_afgl(T0_k, rh0)`, so the fit and LBLRTM see the same profile |
| val_long | 48 | air-to-air, both ends 10-15 km, 100-200 km |

Disjointness is asserted in code (`check_disjoint`) and tested; random sets use fixed seeds. Every case
builds an engine path, and paths longer than 200 km are excluded. Departure from the step list: the
perturbation is the engine's surface T/RH override rather than "water vapour x0.3-2, T +-10 K" on the
whole profile, because that is what a user can actually change; whole-profile scaling is not covered.
For each case LBLRTM is run twice: all seven molecules with continuum (T_tot), and the five
uniformly-mixed gases lines-only (T_mix), the same split the existing fit uses.
Checks: the user-profile route (MODEL 0 with the repo's AFGL arrays) reproduces LBLRTM's built-in
atmosphere to < 1e-3 in band transmittance, for horizontal and air-to-air paths, tropical and US
standard; LBLRTM's H2O column for a perturbed path is within 1 % of the engine's.
Cost, measured while another job was using all four cores (so an upper bound): per case, total CPU for
both runs over 700-11100 cm^-1 is about 7 s horizontal, 34 s slant to ground, 49 s air-to-air and 560 s
up to space. That gives about 58 CPU-ks for train and 44 for the held-out sets, roughly 28 CPU-hours,
about 7 h wall on 4 cores. Up-to-space cases were cut from 96 to 54 (train) and 54 to 36 (val) for that
reason; they matter for sky radiance and solar attenuation, not for the target path. The generator is
resumable and writes under `out/` (not committed).

**Step 4 result (machinery; numbers wait for steps 2-3 data).** `irsense.validation.evaluate_lblrtm` compares
any band model with the held-out file `lblrtm_validation.npz` (written by `scripts/pack_validation.py`, which
refuses the training split) and reports, per band (SWIR 0.9-1.7 and 1.0-2.5, MWIR 3-5 and 3.7-4.2, LWIR 8-12
and 8-14): rms, worst case, bias, the target and whether it is met, plus rms by path kind, atmosphere and
split. `irsense validate` uses it by default (`--reference lowtran7` keeps the Phase 0 check) and says so
when no LBLRTM file is installed. `scripts/make_validation_doc.py` writes `docs/VALIDATION.md` from the data
files; today it states "Not run" for LBLRTM and shows the LOWTRAN7 regression (rms 0.0100 MWIR, 0.0155 LWIR,
unchanged). Tests build references by hand (the shipped model plus a known offset) and check the statistics
to 1e-12. Decision recorded: the held-out reference file is intended to ship with the package, with the AER
notice in `THIRD_PARTY.md`; it is derived band-mean transmittance, not line data. Confirm against the licence
text before the first commit of that file.

**Step 5 result (wiring, data-driven; nothing flips until the refit and reference file exist).**
`validity.envelope()` takes altitude, path-length and depression bounds from `lblrtm_validation.npz` when
installed (LOWTRAN7 file otherwise), adds a notice when the range sweep passes the longest validated path
(only against LBLRTM; the LOWTRAN7 set stopped at 20 km), and a notice naming any band that missed its
Phase 4 target when the configured band overlaps it. The confidence tag in `explain.py` names the reference,
fills its numbers from `evaluate_lblrtm`, and lists missed bands. `engine.grid_bounds` now clamps to the
band model's own range (`atmosphere.band_model_range`), not literals, so a model fitted to 0.9 um extends the
spectral grid by itself; with the shipped model the grid and all golden results are unchanged. Provenance
already hashes every `data/*.npz`, so the new file is covered. SWIR stays disabled in `bands.py` and the
config still refuses lambda_min below 1.9 um: that gate belongs to Phase 5 (it needs the SWIR validation in
`docs/VALIDATION.md` plus solar and reflectance work). Strings that still say "LOWTRAN7" (config.BAND_VALID,
module docstrings, the report heading) change with the refit commit, not before, because today they are true.
Found while generating data: an air-to-air chord from the ground to 2 km at 200 km dips below the surface
and LBLRTM stops (FSCGEO); the engine's own geometry does not check that. Such cases are removed from the
sets (chord must clear the ground by 50 m) and the generator records any case LBLRTM refuses as skipped.

**Step 7 result.** `tests/test_band_model_limits.py` (7 tests, no AER software): Goody weak-line limit
(tau -> x - x^2/2g), strong-line limit (tau -> sqrt(xg), checked at x/g = 1e8), closed form at x = g
(g/sqrt 2), monotonicity in amount and overlap, T never rises along a path and is 1 at the sensor, fitted
parameters finite and non-negative on a 20 cm^-1 grid, and the 20 cm^-1 mean of an isolated weak Lorentz
line against 1 - (SN/w)(2/pi)atan(w/2g) within 5e-6 (this checks the harness's averaging step without
LBLRTM). They run against whichever band model is the default, so they also guard the refit. Range
additivity of LBLRTM output and the single-line area check are in `tests/test_lblrtm_harness.py`. The
plan's "Beer-Lambert additivity of the model" is not tested: a Goody band model is not multiplicative over
legs by construction, so that test would be wrong.

**Refit result (2026-12-12).** Training: 936 LBLRTM paths (`scripts/fit_band_model.py`, 12 s on 4 cores); held-out
scoring on val (576), val_long (46 of 48; LBLRTM refused 2, recorded as `.skip`) and val_perturbed (72) = 694
paths, none used in the fit. The fitted file is `src/irsense/data/molecular_band_model.npz` (520 bins, 710-11090
cm^-1 = 0.9-14 um); the Phase 0 fit stays as `molecular_band_model_lowtran7.npz`. All six bands meet their targets
(table in docs/VALIDATION.md, generated from the data files). Where the margin is thin: LWIR 8-12 um on
up-looking paths (rms 0.0325 on that class, above the 0.03 band target though the pooled band is 0.0154) and on the
long cold paths (val_long rms 0.0231 in 8-12 um, 0.0296 in 8-14 um against the 0.03 target). Those are the first
places to look if a later change loosens the fit. Targets were not changed and no band was dropped from the envelope.

Effect on the engine (default config, range sweep 1-300 km, other settings at their defaults; before = Phase 0
LOWTRAN7 fit, after = LBLRTM fit):

| Band | Atmosphere | Pd 0.9 before | Pd 0.9 after | Pd 0.5 before | Pd 0.5 after |
|---|---|---|---|---|---|
| MWIR | midlat summer | 93.1 km | 101.4 km | 101.8 km | 116.1 km |
| MWIR | tropical | 67.3 km | 70.8 km | 74.0 km | 76.4 km |
| MWIR | subarctic winter | 132.2 km | 148.4 km | 152.6 km | 167.2 km |
| LWIR | midlat summer | 61.0 km | 61.8 km | 65.0 km | 69.5 km |
| LWIR | tropical | 25.3 km | 28.9 km | 26.9 km | 31.1 km |
| LWIR | subarctic winter | 193.3 km | 196.3 km | 206.4 km | 208.1 km |

Ranges rise by 1-15 % because LBLRTM is more transmissive than LOWTRAN7 in the MWIR (measured earlier: LOWTRAN7 vs
LBLRTM bias +0.015 to +0.031 in the 3.7-4.2 um window). The cause was not separated (line data, continuum, or LOWTRAN7's
own band-model error).

Guided scenarios: three claims were re-checked and changed because the model's numbers moved, not because the
physics argument changed. humid-band: cold dry air now passes 150 km in both bands, so the sweep is 2-300 km and the
claim (LWIR at least as far as MWIR in cold dry air) holds with LWIR 182 km against MWIR 152 km. frames-fpn: 16 frames
add 14.5 % at 0.1 % FPN (was 1.7 %), so "under 10 %" became "under 20 %". pfa: the 10,000-fold Pfa cut costs 14 %
(was 4 %), so "less than 10 %" became "less than 20 %". The bounds are loose on purpose and were set after seeing
the numbers; they guard the direction and rough size of each effect, not a precise value.

Goldens: `tests/golden/` (Phase 0 numbers) is still checked, under the LOWTRAN7 fit; `tests/golden_lblrtm/` holds
the new snapshots under the shipped model (`scripts/make_golden.py`; `--phase0` rewrites the old set).

Cost (this container, one process, default config): cold full evaluation 0.21-0.23 s before, 0.24-0.25 s after;
atmosphere edit 0.17 s before, 0.20-0.21 s after; sensor edit 0.045 s / 0.042 s; preview 0.023 s both; 32-member
ensemble 1.8 s before, 2.0 s after; peak resident memory 128 MB before, 129 MB after. The grid is cut to the
configured band plus a margin, so the 520-bin file costs little. Not measured on Render's free tier itself.

Not done / limits: HITRAN's own terms were not read (hitran.org unreachable); the AER notice ships with the
reference file. The engine's air-to-air geometry does not check for ground blockage (LBLRTM does; such cases
were removed from the sets, so the fit says nothing about them). Whole-profile perturbations (scaling the entire
temperature or humidity profile) are not in the cases; only the surface state is perturbed. Up-looking cases to space
were trimmed (54 train). The filter controls still stop at 1.9 um; the band model covers 0.9-14 um and SWIR
awaits Phase 5 for the detector side.

**Steps, each with its own check.**

0. **Access and licences.** Attach the repos, record versions (commit hashes), licences and the line-file
   version in `THIRD_PARTY.md` and `docs/VALIDATION.md`. Gate: a clean build of LNFL and LBLRTM, and the
   shipped example run reproduces its reference output.
1. **Reference harness, `scripts/lblrtm/`.** Python writes the TAPE5 input and runs LNFL, LBLRTM and a
   reader for the result. Inputs: the same six AFGL atmospheres the engine uses (from
   `scripts/extract_afgl.py` data; LBLRTM's built-in AFGL models are compared with them first, as a
   consistency check); horizontal paths at altitude (IPATH 1) and slant paths between two altitudes
   (IPATH 2, both H1 and H2); transmittance mode. Molecular only (no aerosol), as the LOWTRAN7 reference
   was. Output is convolved to the 20 cm⁻¹ bins of the band model, extended to cover 700–11,200 cm⁻¹
   (0.9–14 µm). Checks: Beer–Lambert additivity (T of two consecutive horizontal legs equals the product
   of the legs); zero-length path gives T = 1; the shipped LOWTRAN7 cases run through the harness and the
   LBLRTM-vs-LOWTRAN7 difference is reported, because that difference is what the old fit inherited.
   Measure seconds per path; this sets the budget for step 2.
2. **Case design (`scripts/build_lblrtm_data.py` writes the sets).** Training and held-out geometries are
   disjoint and drawn the same way: sensor altitude 0–15 km; horizontal paths 0.5–200 km at 0–15 km;
   slant paths between altitudes with depression angles 1–60° and target altitudes 0–20 km (target above
   the sensor included for air-to-air); all six atmospheres. Two additions the LOWTRAN7 set lacked:
   a held-out set of **perturbed atmospheres** (water vapour scaled 0.3–2×, temperature ±10 K) because
   users move humidity and temperature, and a set of **long air-to-air paths at 10–15 km**, where the
   old fit was never tested. Seeds are fixed and written into the data file.
3. **Refit.** Fit the existing per-bin Goody parameters over the extended grid first (mixed gases,
   water vapour lines and continuum, N₂ collision-induced absorption, ozone) and see which bins miss the
   target. If the SWIR overtone bands or the long cold paths cannot meet the target with this form,
   change the functional form per bin (two Goody terms, or a small correlated-k set) and record why; the
   evaluation must stay fast enough for the Phase 1 latency budgets (re-measured, not assumed).
   The wavenumber grid grows from 216 to about 520 bins, but `engine.grid_bounds` already snaps the
   grid to the band window, so MWIR and LWIR runs do not slow down (to be measured).
4. **Validation and report.** `irsense validate` compares the shipped model with held-out LBLRTM paths
   and prints, per band (SWIR 0.9–1.7 and 1.0–2.5 µm, MWIR 3–5 and 3.7–4.2, LWIR 8–12 and 8–14): rms,
   worst case and bias, per path class (horizontal, slant down, air-to-air) and per atmosphere. The same
   numbers go to `docs/VALIDATION.md` from the data file, not typed by hand. Where a target is missed,
   the validity envelope is narrowed and the report says so.
5. **Wire-up.** `validity.envelope()` already reads its bounds from the validation file, so the new
   altitude, range and band limits flow into the amber badges; the confidence tags (`explain.py`) read
   `run_validation()`. The SWIR button stays disabled until Phase 5 (its gate is SWIR validation in
   `docs/VALIDATION.md`, which this phase produces for the molecular part only). The provenance hashes
   include the new data file.
6. **Existing tests.** The three golden example configs change because the atmosphere changes. Plan: keep
   the old data file loadable under a switch used only by a test that shows the engine still reproduces the
   Phase 0 goldens to 1e-6 with it; then re-baseline the goldens on the new file and put the per-config
   difference (range at Pd 0.9 and 0.5, MWIR and LWIR) in the report. Guided-scenario claims
   (`tests/test_scenarios.py`) must still hold; if one flips, the claim is wrong and is rewritten.
7. **Hand-computable tests for the new code.** Beer–Lambert additivity of the model and of LBLRTM output
   (above); the Goody weak-line limit τ → kA and strong-line limit τ → √(kAγ); monotonicity of T in path
   amount; band-mean transmittance of the harness against a single analytic Lorentz line (so the
   convolution step is checked without LBLRTM).

**Cost and risks.**

| Risk | Mitigation |
|---|---|
| LBLRTM is slow for a few hundred paths over 10,000 cm⁻¹ | Measure in step 1; run 4 in parallel; split the spectrum into windows; cut the case count before cutting the geometry range. |
| Line-file or continuum licence blocks shipping a reference table | Ship coefficients only; validation table limited to what the licence allows, otherwise `irsense validate` needs the user's own LBLRTM run (documented). |
| The Goody form misses SWIR overtone bands or the long cold paths | Step 3 changes the per-bin form; if a target is still missed, ship a smaller envelope and say so. |
| Fit is good on AFGL atmospheres, poor on real ones | Perturbed-atmosphere held-out set. |
| Refit changes headline ranges users have seen | Before/after table in the report; old file kept behind a test-only switch. |
| LBLRTM does not include aerosol, as for LOWTRAN7 here | Aerosol, fog, rain and cloud stay with the existing extinction code; the refit does not touch them. |

**Decisions that need the user's input before step 0 starts:** (1) permission to attach the AER-RC
repositories; (2) whether a redistributed validation table is acceptable under the HITRAN-derived
terms, or validation should require a local LBLRTM run; (3) whether the perturbed-atmosphere and
air-to-air extras are wanted (they add compute).

## Phase 5 results: SWIR (2026-12-12)

Done in the order the prompt lists (its item 1, the band model to 0.9 um, was Phase 4).

**Deviations from the prompt.** (1) The reference is LBLRTM, not LOWTRAN7, as decided in Phase 4; the "SWIR gate" is
met with the LBLRTM held-out SWIR rows in docs/VALIDATION.md. (2) The solar spectrum is the ASTM G173-03
extraterrestrial table from NREL, not LOWTRAN7's block data, because the LOWTRAN7 source is not part of this
project any more (THIRD_PARTY.md). (3) The SWIR preset window is 0.92-1.7 um, not 0.9-1.7, because the band model's
first usable bin centre is 0.9017 um. (4) No multiple-scattering correction was built: the single-scatter error
is documented with an order-of-magnitude estimate (docs/THEORY.md) and flagged in the UI, not measured, as no
multiple-scattering code is installed here. (5) The reflectance spectra are constructed from published shapes,
not read from the USGS, ASTER or ECOSTRESS libraries (unreachable); docs/MATERIALS.md says so.

**What changed.**
* `radiometry.solar_exo_irradiance_nu`: tabulated spectrum (was a 5772 K blackbody, low by 6.5 % in 0.9-1.7 um).
* `propagation`: Rayleigh extinction and scattering in every path (Hansen & Travis), Rayleigh and Henyey-Greenstein
  phase functions, solar beam attenuated to the scattering height, single-scatter diffuse sky irradiance and an
  azimuth-averaged sky radiance with sunlight.
* `nightsky.py` and `site.airglow_scale`, `site.moon_illuminated_fraction`, `site.moon_elevation_deg`: approximate
  OH airglow with van Rhijn brightening, direct moonlight, flagged approximate.
* `scene.MATERIALS`: tables run 0.9-14 um with emissivity = 1 - reflectance; snow added.
* `detector.dark_current_scale` and `detector.temperature_k`, `detector.dark_ref_temp_k`: diffusion-limited dark
  current scaling with the cut-off wavelength; defaults leave MWIR/LWIR unchanged.
* `bands.py`: SWIR (InGaAs) and eSWIR (extended InGaAs) presets enabled; config band limits 0.9-14 um.
* `validity.py` and a "SWIR scene: approximate, not compared" confidence tag.
* Grid: 10 cm^-1 steps for grids wider than 2500 cm^-1 (0.013 % change in SWIR SNR against 5 cm^-1) and tighter
  edge margins for bands that end below 2.6 um.

**Effect on MWIR and LWIR** (Rayleigh and the tabulated sun; `tests/golden*` re-baselined with
`scripts/make_golden.py` and `--phase0`): largest SNR change 0.17 % (MWIR baseline, clear), pd changes up to 0.23
absolute (light rain, where Pd is steep); LWIR at most 1.4e-5. The Phase 0 goldens are therefore no longer the
untouched-engine numbers; they are the LOWTRAN7-fit numbers with Phase 5 physics.

**Latency** (this container, 24 ranges, one process; seconds):

| Edit | MWIR | SWIR | eSWIR |
|---|---|---|---|
| cold evaluation | 0.34 | 0.58 | 0.60 |
| sensor edit | 0.03 | 0.03 | 0.04 |
| atmosphere edit | 0.25 | 0.44 | 0.53 |
| hour edit | 0.27 | 0.49 | 0.53 |

SWIR and eSWIR atmosphere and site edits are over the 0.4 s target for those edits (they stay under the 2x test
margin); the cost is the wider grid (570-730 points against 280-400) and the added solar paths. Peak memory in
the run: 182 MB.

**What is checked** (`tests/test_swir.py`, 20 tests): solar total and band energy against the table; Rayleigh
against published values and lambda^-4; the standard column and the vertical Rayleigh depth; phase-function
normalisation and the azimuth-average closed forms; Rayleigh-only diffuse irradiance = tau_R E_n / 2; airglow
unit conversion by hand, band-energy conservation, van Rhijn and moon-phase closed forms; the dark-current
scaling by hand; materials (coverage, bounds, water-band dip); Lambertian L = rho E / pi; presets end to end (day
against night, airglow and moon raise night SNR, detector temperature changes the result).

**Not compared with a reference, and where it will be wrong.** Sky and path radiance in haze, fog, rain, cloud
and at low sun (multiple scattering); the reflectance values; the airglow level (factor 2-3); the dark-current
scaling at low temperature. Twilight sky is not modelled. The band-model gate is the only SWIR number that was
compared with a reference code. An SWIR guided scenario with CI claims was not written: at night the
extended-target SNR is nearly range-independent and too low for a Pd 0.9 range with the default optics, which makes
a range-ratio claim awkward; this needs a design decision.

## Clutter-limited detection (2026-12-12)

Added after Phase 5 at the user's request; not a phase of the original prompt. Design in docs/THEORY.md
("Structured clutter"), code in `clutter.py` and `engine.sensor_stage`, tests in `tests/test_clutter.py`.

* New controls: `scene.clutter_rms_fraction` (default 0 = off), `scene.clutter_corr_length_m`,
  `scene.clutter_exponent`, `processing.clutter_window_px`. New results `sigma_clutter` and `scr`; `sigma` and
  `snr` include the clutter, so Pd does too. The noise-budget plot gets a "structured clutter" term.
* With clutter off the results are bit-identical to before (tested), so no golden changed.
* Latency: with clutter on, a sensor edit takes about 0.06 s for 24 ranges (it was about 0.05 s).
* **Not validated against anything.** The spectrum form is the usual power law with an outer scale, the numbers
  are placeholders, the false-alarm threshold stays Gaussian (real clutter has heavier tails), and
  foreshortening, aliasing, edges and clutter in the path radiance are not modelled. The confidence tag and an
  amber validity notice say so.
* No guided scenario with clutter claims was written: any claim would rest on invented clutter statistics.

## Target aspect and geometry view (2026-12-12)

* `scene.target.aspect_deg` (0 = nose-on, 90 = broadside, 180 = tail-on; default 0): the box's visible faces and
  projected size follow from it (docs/THEORY.md, "Target faces and hot spot"). Per-face material and temperature
  offset (`scene.target.nose/tail/side/top.*`) and an optional grey-body hot spot (`hotspot_*`) turn the target into
  a multi-surface one: the radiance is the area-weighted sum of the visible faces. Silhouette areas are checked against
  the convex hull of the projected box; defaults reproduce the single-surface results exactly. Oblique views use the
  equal-area rectangle for sampling. The hot spot is grey-body only (no plume), and face temperatures are inputs.
* Plot 8, "Camera and target geometry" (`engine.view_geometry`, `GeometryPlot.tsx`): side view with line of sight
  and FOV wedge, plan view of the target at its aspect angle with a look-azimuth dial, and the field of view with
  the target silhouette and its size in pixels. Flat-earth drawing, at the selected detail range.

## Generic UAV-class presets (2026-12-12)

`configs/uav_class_{small,medium,large}.yaml`, each with nose-on, broadside and tail-on scenarios, so nine more
entries in the preset menu. They are **generic classes, not any named aircraft**, and every file says so in its
first line. Dimensions, skin heating, hot-patch size and temperature, and the sensors are my assumptions
(listed in each file's header); none comes from a measurement or a datasheet.

* small multirotor class: 0.45 x 0.45 x 0.15 m body, uncooled LWIR sensor at 600 m;
* medium fixed-wing class: 3.0 x 0.6 x 0.5 m fuselage, 450 K exhaust patch, MWIR at 3000 m;
* large fixed-wing class: 11 x 1.4 x 1.5 m fuselage, 600 K grey exhaust patch, MWIR at 4000 m.

The sweeps stay inside the validated envelope (no validity notices; tested). Known limits: the box is the
fuselage only (no wings or rotors, so silhouettes are too small, most of all from above), the target sits at ground
level over the background (an aircraft against sky is not supported), exhaust is grey-body (no plume band emission),
and the sensors were chosen so that Pd falls inside the sweep, not to represent a fielded system.

## Sky background and target altitude (2026-12-12)

First slice of Phase 6 (components 1 and 3 of the IRST list, geometry and backgrounds), done ahead of the rest
at the user's request. Not the IRST mode: the target is still an extended box seen through the imaging detection chain.

* `scene.target.altitude_agl_m` (default 0 = on the ground, unchanged results) lifts the target; the background behind
  it is chosen by the line of sight: ground beyond the target, or sky out to space (docs/THEORY.md, "Airborne target
  and the background behind it"). A fifth face, the underside, is visible from below.
* Geometry panel: the side view now draws the target at altitude and what lies behind it. New medium-class UAV scenarios
  fly the target above and below the sensor (assumed absolute skin temperatures).
* Limits: skin temperature, face illumination and the underside use ground-level weather and sky; no lapse rate or
  airspeed heating (that is the recovery-temperature part of Phase 6, not built); stage attribution is off for
  airborne targets; sensors below about 2.5° depression or looking up are outside the validated envelope (the app says so).
* Not in this slice: point-target intensity, plume emission, scan and false-alarm statistics, cloud and sea
  backgrounds (cloud edges and glint), Phase 6's remaining components.

## IRST page, first slice (2026-12-12)

Phase 6 is built as a second page, as the user asked, so the generic imager page is unaffected. Scope was narrowed to a
generic grey-body point source (temperature, area, emissivity): no plume, hot-part, Mach-heating or warning-time model.

- `irst_config.py`: its own config and control schema; the band, atmosphere, site, optics and detector sections reuse the
  imager's dataclasses, and thermal-detector and ground-weather keys are not offered.
- `irst.py`: intensity, aperture irradiance, point-source PSF fraction, noise plus angular clutter, Pd and false-alarm rate
  with M-of-N, detection range at Pd 0.5 and 0.9 against the allowed false-alarm rate.
- API `/api/irst/{schema,presets,evaluate}`; page at `?view=irst` with an Imager | IRST switch; presets in `configs/irst/`.
- Tests: `tests/test_irst.py` (inverse square, M-of-N closed form, threshold by hand, PSF-fraction limits, scaling, schema).
- Slice B (below) completed the rest of the narrowed scope.

## IRST page, second slice (2026-12-12)

Scan and search (staring, step-stare, panoramic: field of regard, tiles, dwell, revisit, smear limit, sun-exclusion warning), cumulative Pd over
scans, optional log-normal fluctuation, cloud (finite optical depth, sunlit or shaded, edge-density clutter) and sea (Cox–Munk glint)
backgrounds, a band comparison endpoint and panel, the scan/sun diagram, and `docs/IRST_EXAMPLE.md` (generated by `scripts/irst_example.py`,
recomputed independently of `irst.py`, enforced by `tests/test_irst_example.py`).

Phase 6 gate: physics tests pass and one worked case is reproduced independently. **Left out of Phase 6 by decision:** plume, hot parts,
recovery-temperature heating and warning time. **Synthetic sky image:** built (one random draw of the assumed statistics at one range). Cloud, sea, clutter, fluctuation and the Gaussian
tail are unverified assumptions (amber notices); nothing on the IRST page was compared with measurements.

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

## Phase 7 results (2026-12-12)

Delivered: packaging for non-editable installs (`setup.py` copies `configs/` and `web/dist/` into `irsense_server/_bundle/`; the app
and `irsense init` fall back to it when the source tree is absent), resource limits on the IRST endpoints (120 ranges, two concurrent
calculations, six queued, then 429; before this a 400-range request took about 16 s and requests were unbounded), an accessibility pass
(axe-core WCAG 2 A/AA in `web/e2e/a11y.spec.ts`: fixed a filled-button contrast of about 4.0 and link-text contrast in the drawer, and
the "How" button's accessible name, which did not contain its visible text), the IRST section of the generated `docs/VALIDATION.md`,
`THIRD_PARTY.md` (axe-core, dev only), and the README install-and-limits section.

Gate: a fresh clone installs into a clean venv from the lockfile (`pip install --no-deps .`), and the installed server, run from a
different directory, served the page, 2 imager presets and 5 IRST presets and answered `/api/irst/evaluate`. Not tested: an air-gapped
machine as such (the app makes no runtime requests and the Playwright suite passes with non-local requests blocked), Windows or macOS,
Python 3.12 only on 3.13 (`requires-python` is now `>=3.12`, owner decision), and screen readers.

Owner decisions after the Phase 7 report: keep the AER-licensed LBLRTM-derived reference file in the public repository (as already
recorded under Phase 4, with the AER notice and acknowledgement in `THIRD_PARTY.md`), and require Python 3.12 or newer.

## Wyrmsight slice one

Chapters 1–2 of Wyrmsight (six puzzles, two Provings, one change request), built in the order of the technical doc's
"Slice-one work breakdown", with teaching tasks T1–T3 added before task 5 (Zach's teaching principles, 2026-12-13).
Branch `wyrmsight/slice-one`, one commit per task. Deviations are W1–W53 above. A fresh-reader check joins task 10's playtest.

- [x] 1. Data model and loader (`model.py`, `loader.py`), `irsense wyrmsight check`; Ch 1–2 YAML with placeholders
- [x] 2. Ledger (`ledger.py`): replay, reopen, save format, share-link encoding
- [x] 3. IRST attribution in the engine (`irst_attribution.py`), confidence tag, layering test
- [x] 4. Judge (`judge.py`): metrics, validity gate, stars (`crossover_hours` in task 5; no economy in slice one, W11)
- [x] T1. Teaching schema and content tests: story opening, `teaches`, `needs`, `support`, equations library,
  four-tier hint ladder, `lesson` type, teach-before-test order check; Prologue and lesson data (W25, W26, W29)
- [x] T2. Prologue playable: engine spectrum endpoint, lesson view with explorable spectrum, steps 0.1–0.3 (W26, W27)
- [x] T3. Puzzle 1.1 reworked: slice table and plot in the prompt, new hint ladder, working shown on a wrong answer (W28)
- [x] 5. `solve` and `freeze` CLI; six puzzles and two Provings with engine-set values
- [x] 6. Change-request engine (`requests.py`) and the redeploy request
- [x] 7. API router (`wyrmsight_api.py`): campaign, puzzle, judge, lock, preview, replay, export, codex
- [~] 8. Frontend: view, reducer, panels, Lens toggle (Chapter 1 playable; Chapter 2 needs its resolves and a check, W42)
- [x] 9. Persistence: autosave, save file, replay and regrade
- [~] 10. End-to-end and latency tests; story text pass; three-person playtest with a fresh-reader check per chapter (Chapter 1 done except the human playtest)

### Task 1 results: data model, loader, check (2026-12-12)

Built:

| Item | Where | Check |
|---|---|---|
| Frozen dataclasses: Campaign, Chapter, Puzzle (Provings are puzzles of type `proving`), ChangeRequest, Step, Unlocked, Requirement, AnswerItem, Stars, Debrief, FairnessTest, LexiconEntry, Breed, Region, Mentor; metric vocabulary; plot ids per page; the `PLACEHOLDER` sentinel | `src/irsense/wyrmsight/model.py` | `tests/wyrmsight/test_content.py` |
| Loader: schema of every file (unknown keys refused), references, unlocked keys against the page schema, presets against `BAND_PRESETS`, puzzle limits inside the hard limits, every override block built into a page config, fairness designs as legal moves, explain keys, plot ids, lexicon keys, story references; every issue with file and line | `src/irsense/wyrmsight/loader.py` | 28 broken-content cases, each asserting the message (and the line where it matters) |
| `irsense wyrmsight check [--data DIR] [-q]` | `src/irsense/wyrmsight/cli.py`, dispatched lazily from `irsense/cli.py` | CLI tests; exit 1 on errors |
| Content: Chapters 1–2 (six puzzles, two Provings), the redeploy request, lexicon (31 terms), copper drake, Steaming South and Frostmarch | `src/irsense/wyrmsight/data/` | loads with 0 errors, 20 placeholder warnings |
| Packaging | `pyproject.toml` package-data | a built wheel contains the data and loads the campaign from outside the source tree |

Decisions made along the way:

* A puzzle's `base` and each step's overrides are resolved at load time: `use:` entries (breeds, regions) first, then
  the inline overrides. Steps and requirements refer to each other by step label.
* Fairness designs (`reference_solution`, `must_fail`) are required only when a puzzle has unlocked controls and a
  requirement. Answer-graded puzzles (1.1, 1.3, 2.2) are judged on the answer; 1.3's hour control is for exploring.
* The answer metrics added to the technical doc's vocabulary: `band_emission_fraction` (pure radiometry, 1.1),
  `range_pd90_ratio` between two steps (2.2) and `crossover_hours` on the imager page (1.3, answered as an interval).
  Their computation is the judge's (task 4).
* `diagnose` and `map` puzzles are refused by the loader with the engine work they wait for.
* No misconception text and no direction-stating story text yet: every one would claim which band wins before an
  engine run has said so. They are written in task 5 against solved values.
* Scenario inputs chosen as an author (marked "authoring input" in the YAML): 2.2's near-ground geometry, 2.3's haze
  (5 km visibility) and drake altitude (500 m), 1.3's concrete ledge. They are revisited when the puzzles are solved.

Placeholders left (20): every requirement value and star threshold, 1.3's hour tolerance, 2.2's ratio tolerance, and
every reference and must-fail design. 1.1's 25 % tolerance is the design doc's game rule, not an engine number.

Tests: 47 new (`tests/wyrmsight/test_content.py`); full suite 549 passed, 5 skipped (was 502 passed, 5 skipped).
No existing file's behaviour changed; `irsense/cli.py` gained the `wyrmsight` dispatch only.

### Task 2 results: ledger (2026-12-12)

Built (`src/irsense/wyrmsight/ledger.py`; `LedgerEntry` and `SaveGame` in `model.py`):

| Item | Check (`tests/wyrmsight/test_ledger.py`, 36 tests) |
|---|---|
| Replay: a page's design is the defaults plus the active entries' diffs in seq order (`guided.merge`); a band lock is the whole preset; only a puzzle's `locks` persist (1.3's explored hour does not) | replay equals `with_overrides` of the merged diff; empty ledger equals the defaults |
| Shared sections (band, atmosphere, optics, detector) copied to the other page, filtered to keys it offers (W19) | LWIR locked on the IRST page appears on the imager page; geometry does not |
| Lock rules: a locked puzzle can be relocked only by a change request that names it; designs must be legal moves and not placeholders | refusal cases |
| Reopen: appends an entry with `supersedes` and `reopened_by`; old entries never edited; both versions kept; later decisions stay locked | |
| `validate`: consecutive seq, one active entry per puzzle, supersede chain, request names the puzzle, page matches, design legal, diff derived from design, replayed configs valid | 9 broken-ledger cases plus an invalid replayed config |
| Entry provenance: model and schema version and the hash of the page config itself (W6) | IRST-only keys change the hash |
| Save format `wyrmsight-save/1`: JSON round trip (byte-identical on the second pass), newer formats refused, older ones through `MIGRATIONS` (empty; the hook is tested with a fake format 0), tampered diffs refused, a save naming a removed puzzle resumes at the chapter start | |
| Share link (W18): `w1.` + base64url(raw deflate(JSON of the active decisions)); decoding re-locks every move, caps the decompressed size at 64 KB and refuses non-base64url text | round trip gives identical configs and token; Node's built-in `DecompressionStream('deflate-raw')` decoded a token by hand |

Not done here (by the plan): regrade on an engine-version change (task 9 with `POST /replay`), the change-request
engine's two-reopen termination limit (task 6), browser autosave (task 9).

Tests: 36 new; full suite 585 passed, 5 skipped.

### Task 3 results: IRST attribution in the engine (2026-12-12)

Built: `src/irsense/irst_attribution.py`, the only engine addition of slice one, beside `attribution.py`.
`parts(icfg, ranges)` rebuilds every stage quantity of `irst.evaluate` (source intensity and fluctuation, transmittance,
apparent background and its clutter base and cloud-edge contrast, point fraction, sensor with its integration-time caps,
clutter, threshold with M of N and looks available); `snr`/`pd` recompute the chain from them; `attribute(old, new)` is the
symmetric one-at-a-time swap of `attribution.py` over seven stages (W20), same result format. The integration time is
recomputed from the swapped background as the evaluation does; the blur and clutter-filter fractions stay at their own
design's values. No existing module changed except a new `irst_attribution` confidence tag in `explain.py`.

| Check (`tests/test_irst_attribution.py`, 24 tests) | Result |
|---|---|
| SNR and Pd rebuilt from the parts equal `irst.evaluate` in seven cases (sky, ground, sea with glint, cloud with edges, panoramic with fluctuation, step-stare without clutter, too few looks) | bit-identical (asserted to 1e-12) |
| Identical designs | every effect and the interaction exactly 0 |
| A change confined to one stage (source temperature or area, false-alarm rate, M of N, clutter rms, read noise) | that stage only, effect = total to 1e-12 |
| Swapping every stage turns the old design into the new one | identical SNR and Pd |
| Threshold-only change in the dB regime | exactly 20 log10(k_old / k_new) |
| Humid air: transmission and background only; altitude: path stages (and blur, clutter through turbulence) only | |
| Doubling the source intensity | SNR ratio in (1.995, 2): the signal's own shot noise only lowers it |
| Band change; no line of sight | reported as not separable, with the reason |

`tests/wyrmsight/test_layering.py` (4 tests): no engine module imports `irsense.wyrmsight` (AST scan, relative imports
resolved; the detector itself is tested on five violating forms); `cli.py` imports the game only inside its function;
importing every engine module in a fresh interpreter leaves `irsense.wyrmsight` unloaded.

Found while testing: 3-of-3 confirmation at the same false-alarm rate gives *more* range than 2-of-3 for the default
config (the stricter confirmation allows a lower per-look threshold). The test first assumed the opposite; it now asserts
only that the change is attributed to the threshold. Worth remembering for Chapter 6 claims.

Cost (this container, default config, 36 ranges, warm caches): about 0.2 s for a source or threshold edit, 1.3 s for an
altitude edit, 2.6 s for a humidity edit (each runs two `parts`, the second needing new paths). That is within the
technical doc's 10 s background budget for request ranking, and over the 2 s judge budget if run inline with a verdict on
an atmosphere change; the judge (task 4) should compute it after the verdict, as the explorer does with its chip.

Tests: 28 new; full suite 613 passed, 5 skipped.

### MVP results: puzzle 1.1 playable (2026-12-12)

Asked for by the owner after task 3 (W23). Open `irsense serve`, then `http://127.0.0.1:8000/?view=wyrmsight`.

| Item | Where | Check |
|---|---|---|
| Judge core: placeholder refusal, candidate legality, ledger replay plus base, step evaluation on both pages, validity gate (W5, W22), requirements with `beyond`/`never` bounds, worst-case margin, slate answers against engine numbers, prediction resolved by the engine, margin and insight stars, misconception for a wrong prediction, the engine's working; debrief attribution as a separate call | `src/irsense/wyrmsight/judge.py` | `tests/wyrmsight/test_judge.py` (27): band fraction against adaptive quadrature to 1e-6 and its limits (whole curve 1, additive), 1.1's claims (8–12 µm share larger, peak near 9.5 µm), tolerance edges, the reveal rule, refusals, range-status bounds, an engine-backed requirement with the gate failing at the default geometry and passing inside the envelope, determinism with the engine in the loop |
| Engine number for 1.1: share of a 305 K blackbody in 3–5 µm = 1.43 %, in 8–12 µm = 26.7 % | `judge.band_emission_fraction` (`radiometry.planck_nu`, Simpson, Stefan–Boltzmann total) | as above |
| API: `GET /api/wyrmsight/campaign`, `GET /puzzle/{id}` (no misconception text or answers), `POST /judge`, `POST /lock` (re-grades, refuses a fail, requires a rationale, advances the position) | `src/irsense_server/wyrmsight_api.py`, mounted in `create_app` through the IRST compute slots | `tests/wyrmsight/test_wyrmsight_api.py` (12) |
| View: brief, mandatory prediction (frozen once committed), slate with percent inputs, a calculator without `eval` (constants and functions), three hint tiers, test-fire, debrief (pass/fail, engine numbers when passed, misconception, KaTeX Real-physics panel, insight stars), lock with a one-line reason, ledger panel, autosave to browser storage, download save, start over; puzzles not yet gradeable show "being set from engine runs" | `web/src/wyrmsight/` (lazy chunk, 13 kB; `App.tsx` gained the `?view=wyrmsight` branch) | reducer and calculator tests under plain Node (`node --experimental-strip-types src/wyrmsight/state.test.ts`, 8); `web/e2e/wyrmsight.spec.ts` (3): the whole 1.1 loop including a miss, a revise, a hint, the lock and resume after reload, plus axe-core WCAG A/AA in light and dark |

Existing views: the full Playwright suite passes (35 tests, including the imager and IRST latency and axe checks); the CSP
and dependencies are unchanged; `web/dist/` rebuilt and committed. Full pytest: 652 passed, 5 skipped.


### Task T1 results: teaching schema and content tests (2026-12-13)

What was built:
- **Schema** (`model.py`, `loader.py`). Every puzzle now has a required `story` (who needs the answer and why) and
  `teaches` (concept ids). It may also have `needs` (equation ids), `support` (for each needed equation: `card`,
  `derivation` and/or `worked_example`), a `method` (`slice_table`, `spectrum_plot` or `page_plot`; required for every
  estimate) and `graded` (false only in the Prologue). Hints are now a typed ladder: `nudge`, `equation`,
  `worked_example`, `first_step`. A new `lesson` content type (story, teaches, builds_on, sections of text, a spectrum
  plot, an equation card or a derivation) sits in a chapter's `lessons:` list and is placed by `before: <puzzle>`.
  A chapter may be the Prologue (`prologue: true`, number 0).
- **Libraries.** `data/concepts.yaml` holds 11 concepts. `data/equations.yaml` holds `wien-peak` and `band-share-sum`,
  each with a card, a worked example at numbers other than any puzzle's, and (for Wien) a four-step derivation in
  which each step is one small calculation.
- **Engine-derived numbers** (`formulas.py`, new, pure). These are the band share (moved from `judge.py`), B_λ, the
  peak wavelength found by maximising the engine's Planck curve, the Wien constant measured the same way
  (2897.77 µm·K, equal to hc/(x·k) to 1e-6), and slice tables. `judge.py` no longer types in 2897.77, and it grades a
  new pure metric, `peak_wavelength_um`. `teaching.py` (new) fills `{b}` and `{result}` in content text from these
  functions and renders the hint ladder, equation cards and slice tables for the API.
- **Data.**
  - The Prologue is `campaign/ch0.yaml` plus `story/prologue-aerie-calls.md`. It has lesson 0.1 and ungraded steps 0.2
    (three peaks) and 0.3 (adding the 8–12 µm slices for a 250 K stone).
  - There are six draft lessons for Chapters 1–2: reach and the whole crystal; crossover; the thirsty sky; fog;
    height and path.
  - Every puzzle has a story opening and draft hint ladders.
  - Puzzle 1.1 now needs both equations. Its method is a 305 K slice table and its ladder is the one in Zach's brief.
  - A Master Artificer mentor was added.
- **Checks** (`irsense wyrmsight check`), each reported with its file and line:
  - a needed equation without support;
  - support the equation cannot give;
  - a missing story;
  - a missing or partial ladder, where a puzzle that needs an equation must climb all four tiers;
  - an estimate without a method;
  - a concept tested before a lesson introduces it;
  - a lesson building on an idea not yet introduced;
  - Prologue rules.
- **API.** `/puzzle/{id}` now also returns `story`, `teaches`, `graded`, `hint_ladder`, the needed `equations` (with
  cards and worked examples filled in) and the `method` (with the slice table). `hints` stays a list of plain strings,
  so the MVP view works unchanged. `/campaign` leaves out the Prologue until its view exists (T2).
  `Campaign.puzzle_order()` lists graded puzzles only (the ledger's decisions), so a new save still starts at 1.1.
  `Campaign.sequence()` lists everything in play order.

Checks run: 37 new tests in `tests/wyrmsight/test_teaching.py`: 13 on the shipped content and the engine numbers, 24
broken-content cases. Full pytest: 689 passed, 5 skipped (652 before). Existing tests were updated for the Prologue chapter and the four-tier ladder.
`irsense wyrmsight check`: 0 errors, 20 placeholder warnings. The Wyrmsight Playwright tests pass (3/3); no other
frontend file changed.

Not done here: the Prologue view and the spectrum endpoint (T2); rendering the ladder, equation cards, slice table and
working on a wrong answer in the 1.1 view (T3); judging ungraded steps without a prediction (T2). Lesson text other
than the Prologue's is a draft for task 10's story pass.

### Task T2 results: playable Prologue (2026-12-13)

What was built:
- **API** (`wyrmsight_api.py`, `teaching.py`).
  - `GET /api/wyrmsight/lesson/{id}` returns a lesson's story and sections, with equation cards and derivations
    filled in from the engine.
  - `GET /api/wyrmsight/spectrum?t=…[&lo=&hi=]` returns blackbody curves from the engine's Planck function, with each
    curve's peak and its share in the band. It allows 1–6 temperatures in 50–6000 K and a band inside 0.5–40 µm, and
    takes about 2 ms, so it runs inline rather than in the IRST compute slots.
  - `POST /api/wyrmsight/check` checks a guided step: answers only, no save and no prediction.
  - `/campaign` now includes the Prologue chapter and every chapter's `sequence` of lessons and puzzles.
  - `/lock` refuses guided steps.
- **Judge.** An ungraded step takes no prediction, gives no stars and no ledger entry, and always returns the engine's
  number and working, including for a wrong answer (principle 7). For a band with whole-micron edges, the working now
  includes the slice sum ("Adding the one-micron slices from the table: … = 20.65 %").
- **View** (`Prologue.tsx`, `SpectrumPlot.tsx`, `Tex.tsx`; `WyrmsightApp.tsx` routes to it).
  - A new player opens on the Prologue.
  - 0.1: story, the explorable spectrum (log axes, a body you can add at 200–2000 K, a band you can shade, a table
    under the plot), and the "work it through" derivation revealed one step at a time, ending in the reference card.
  - 0.2: story, brief, the spectrum to read from, the reference card, the derivation and the worked example (as the
    puzzle's `support` lists), a slate in µm with a calculator, the four-tier hint ladder, and Check. A wrong answer
    opens "How to get there" with the engine's working.
  - 0.3: the 250 K slice table and the slate in percent. After Check, the plot shades 8–12 µm with its share, so the
    player can compare their sum with the plotted answer.
  - Back, Next, "Skip the Prologue" and "Begin Chapter 1". Progress survives a reload (W31). A Prologue button in the
    top bar reopens it.

Checks run:
- 7 new API tests (lesson, spectrum, check of each step including a wrong answer, refusals, no lock).
- 1 new node test for parsing Prologue progress.
- A new Playwright play-through of the whole Prologue: it explores the plot, makes a wrong forge peak, sees the
  working, corrects it, adds the slices, compares with the plot, reloads, begins Chapter 1, and confirms the ledger
  is untouched. Axe checks run on the lesson and on step 0.2 in light and dark themes.
- The 1.1 tests now start with the Prologue marked done.
- Full pytest: 696 passed, 5 skipped. Full Playwright: 38/38, including the existing views and their latency tests.
  Node tests: 9 passed. web/dist rebuilt.

Screenshots: `/mnt/project-files/wyrmsight/prologue-0-1-lesson.png`, `prologue-0-2-wrong-answer.png`,
`prologue-0-3-slices.png`.

### Task T3 results: puzzle 1.1 reworked (2026-12-13)

What was built:
- **Judge and API.** `judge(..., show_working=True)` reveals the engine's numbers and working for a graded puzzle after
  a miss. It is refused unless `hints_used` is at least the length of the ladder, so seeing the working costs the
  no-hints star (W28). `/judge` and `/lock` accept `show_working`. The working for each band now ends with the slice
  sum for this problem's numbers ("0.24 + 1.19 = 1.43 %").
- **View** (`WyrmsightApp.tsx`; shared blocks moved to `Teaching.tsx`).
  - 1.1 opens with its story (the Alchemist can afford one kind of crystal), then the question.
  - The slate opens on "What to work from": the 305 K slice table and the drake's spectrum (exact numbers hidden),
    then the reference cards for both equations.
  - Hints are labelled by tier: nudge, then the equation (its reference card), then the worked example (1500 K
    forge), then the first step.
  - After a miss, "Show me the working" opens "How to get there" for each answer, with this problem's numbers. The
    reducer's `showWorking` event charges the whole ladder, and the player then revises and test-fires again.

Checks run:
- 1 new judge test.
- 1 new API test.
- 1 new reducer test.
- A new Playwright test of 1.1. It checks the story, the table, the plot, both cards, the four labelled tiers, the
  hidden numbers before the working, the working with the slice sum, and the star cost. Axe runs on the slate with
  the full ladder and on the debrief with the working.
- Full pytest: 698 passed, 5 skipped.
- Full Playwright: 39/39, including the existing views and their latency tests.
- Node tests: 10 passed.
- web/dist rebuilt.

Screenshot: `/mnt/project-files/wyrmsight/puzzle-1-1-reworked.png`.

Noted, not changed: since the MVP, a failed 1.1 debrief already says which prediction was right and shows the
misconception text. That reveals the direction (not the numbers) before the estimate passes. To reconsider in task 10.

### Task 5 results: solve and freeze; every slice-one value set from engine runs (2026-12-13)

What was built:
- `irsense wyrmsight solve <puzzle>` and `freeze <puzzle>` (`solve.py`). Solve builds the reference ledger (every
  earlier graded puzzle locked at its reference solution, in play order). It judges every candidate (each choice, or
  a 10-point sweep plus the authored design) and prints each design's worst-step value, pass or fail, and any
  envelope notices. It then applies the puzzle's rule (W32). Freeze writes the requirement, reference solution,
  must-fail designs and `frozen_with` into the YAML by replacing those scalars in place, so comments and layout are
  kept. It refuses when an earlier puzzle is not frozen, when a reference or must-fail design trips the validity
  envelope, or when there is no real decision.
- **W22 resolved by geometry.** `settings.yaml` defines three settings, each documented as authoring inputs:
  - `aerie-patrol`: IRST, 25 mm glass, 3 km over a drake at 500 m, sweep 3–55 km.
  - `high-patrol`: the same glass and drake, sweep 13–55 km, with the altitude left to the control or the ledger.
  - `aerie-watch`: imager, 50 mm glass at 3 km, sweep 3.5–60 km.
  Every requirement step now sits inside the validated envelope. 2.3's altitude limits are 3–12 km, so every legal
  move stays inside it too.
- **Judge.** `crossover_hours` is implemented (imager steps report `engine.diurnal` crossings), with interval
  answers and the `nearest_hour` prediction rule (W34). 2.2's tolerance is the design doc's 25 % estimate rule.

Values (model 0.2.0.dev0):

| Puzzle | Rule | Engine values | Frozen |
| --- | --- | --- | --- |
| 1.2 Brightest Is Not Best (imager) | split | noon: MWIR beyond 60 km, LWIR 51.9 km | reach ≥ 55.8 km; MWIR passes, LWIR fails |
| 1.3 The Roosting Drake (imager) | answer | crossings 06:06 and 17:17 | interval within ±0.5 h, at most 3 h wide |
| First Proving (imager) | split | worst of noon and dusk: LWIR 17.9 km, MWIR 8.6 km | reach ≥ 12.4 km; LWIR passes, MWIR fails |
| 2.1 The Thirsty Sky | split | Steaming South: MWIR 26.8 km, LWIR 19.2 km | reach ≥ 22.7 km; MWIR passes, LWIR fails |
| 2.2 Valley Fog | answer | clear 27.9 km, fog 5.15 km at 10 km valley haze | ratio within 25 % |
| 2.3 Climb Above It | 31.3 | 28.8 | 6 km |
| Second Proving | reference | MWIR at 6 km: Frostmarch 52.3 km, Steaming South 31.4 km | reach ≥ 31 km |

`irsense wyrmsight check`: 0 errors, 0 placeholders.

Checks run:
- `tests/wyrmsight/test_fairness.py` (17 tests). From the reference ledger:
  - every reference solution passes with no validity-gate notice;
  - every must-fail design fails;
  - every slate answer has an engine value, and stating it passes;
  - every frozen value equals a fresh solve with this engine (the regrade guard);
  - plus tests of the rounding, a freeze that changes only the frozen lines, and the split's refusal of a tie.
- Judge tests for crossover windows and the gate on an out-of-envelope IRST step.
- Older tests that assumed placeholders, or Chapter 1 on the IRST page, are updated.
- Full pytest: 716 passed, 5 skipped. Full Playwright: 39/39.
- The MVP view still plays estimate puzzles only: 1.2 and later show "design controls arrive in the next build"
  (task 8), since they are now gradeable.

Follow-ups noted:
- 2.1's prediction ("does the winner hold in the Frostmarch?") has no `resolve` yet. The engine says yes: MWIR gives
  51.7 km against 22.7 km.
- The change request's added Steaming South step on the First Proving is checked in task 6.
- The Second Proving's 31 km leaves no margin over the reference design. That is by the `reference` rule, but worth
  a playtest look.

### Task 6 results: change-request engine and the redeploy request (2026-12-13)

What was built:
- `requests.py`, the technical doc's seven steps. `after_lock(campaign, ledger, puzzle)`:
  - fires scripted requests on the first lock of their `on_lock` puzzle (W36);
  - re-runs every locked Proving with the steps fired requests add, memoized on (Proving, config and steps hash,
    engine version);
  - for a failure, finds candidates (the request's `reopens`, or the decisions feeding the Proving plus its
    `depends_on`), ranks them by the best worst-step margin a short sweep reaches (every choice, or 5 values across
    the puzzle limits), then by recency, and keeps the top two;
  - builds the request: failing steps, attribution from the Proving's first step at its lock to the failing step
    now, the dominant stage and the mentor for it, and the previous designs to pre-fill;
  - terminates: two reopens per request, two reopens of a decision by the same Proving, then the reference offer,
    then `waived` (W37).
- Ledger: `may_reopen` accepts scripted ids and `design:<proving>`; saves validate `pending_requests`. Band and
  detector no longer carry across pages (W35).
- API: `/judge` adds fired steps; `/lock` takes `reopened_by`, runs the engine, returns `requests`, keeps the
  reopening ones in `pending_requests`, and while one is open refuses any lock but a reopened decision. The save's
  position moves to the reopened puzzle (`change_request`) or to the first unlocked puzzle.

The redeploy request on the reference path (imager page, model 0.2.0.dev0): locking the First Proving at LWIR adds
"Steaming South noon". LWIR's reach there falls from 51.9 km to 26.7 km, still over 12.4 km, so the request reports a
pass with `pass_text`. The attribution puts the loss in transmission (−25.5 km), so the Weather-Scholar leads.
A save holding MWIR at the Proving fails at dusk; the request reopens the Proving and the sweep finds LWIR recovers it.
No other lock on the reference path fires anything. Re-locking 2.3 at 3 km breaks the Second Proving and gives a
design-driven request that ranks 2.3 first.

Checks run:
- `tests/wyrmsight/test_requests.py` (12 tests): added steps follow the ledger; every reference ledger leaves nothing
  pending and only the redeploy pass is reported; the wrong-glow save reopens and the fix clears it; design-driven
  ranking; the per-Proving reopen limit; a synthetic fog step no band survives terminates with the reference offer
  and then a waiver; determinism and memo; reopen ids; the API lock flow, refusals while a request is open, and
  forged pending requests.
- Ledger tests updated for W35, plus a test that Chapter 2's band leaves the imager page alone.
- Full pytest: 729 passed, 5 skipped. Full Playwright: 39/39. `irsense wyrmsight check`: 0 errors, 0 placeholders.

Follow-ups noted:
- Locking the First Proving takes about 3 s in this container (re-run of three imager steps plus one attribution).
  Task 10 sets the budget.
- The view does not show requests yet (task 8); the API returns them.

### Task 7 results: the rest of the API (2026-12-13)

What was built:
- `POST /preview` (`judge.preview`): reach and SNR curves and envelope notices for a candidate at each step, with
  fired change-request steps added. It returns no requirement, pass or stars, and refuses illegal moves as `/judge`
  does (W38).
- `POST /replay` (`replay.py`): each page's current config, progress (locked puzzles, chapters done, next puzzle),
  whether the engine or content changed, and the regrade report. The regrade runs when the save's engine provenance
  differs from the running engine, or on `force_regrade`. It re-judges each design entry against the ledger as it
  stood at its lock and reports pass and stars before and after. A lost pass flags the save and re-runs that
  chapter's Proving; if the Proving fails, a design-driven change request ("the guild's measurements have improved")
  comes back pending. The returned save carries the current engine. Slate-answer puzzles are skipped (W39).
- `POST /export/trade-study` and `irsense wyrmsight export <save> [-o file]` (`export.py`): Markdown with every
  active decision by chapter (design, rationale, prediction, result, hints), then every change request with what it
  reopened, and any open requests. It reads only the save, so it is instant and deterministic.
- `GET /codex/{id}` (`teaching.codex`), listed in `/campaign` as `codex`: a breed's page with its note, a labelled
  game-assumption line, its grey-body curve against a blackbody at the same temperature, the peak, and the share of
  the glow in MWIR and LWIR. For the copper drake, LWIR holds 26.7 % and MWIR 1.4 %. The page adds that more glow is
  not the same as more reach.
- Task 4 is closed: its last item, the economy rules, is out of slice one (W11).

Checks run:
- `tests/wyrmsight/test_replay_export.py` (13 tests): preview curves with no grade, and its refusals; replay
  without an engine change; a forced regrade of the reference path changes nothing; an engine change that loses
  2.3's pass flags the save and returns a pending Second Proving request; star changes shown both ways; progress;
  trade-study content, reopens and determinism; the export CLI; the codex figures; each endpoint over HTTP.
- Full pytest: 742 passed, 5 skipped. Full Playwright: 39/39.

Follow-ups noted:
- Preview latency against the 1 s budget is task 10's measurement.

### Task 8 results: Chapter 1 playable in the browser (2026-12-13)

What was built (web/src/wyrmsight):
- `Design.tsx`: the design bench (`DesignControls`), a latest-wins preview hook (`usePreview`, 200 ms debounce), and
  the preview: a reach table per step, SNR against range per step, and on the imager page the drake's skin and the
  rock through the day with the chosen hour marked. The crossing hours are not drawn; reading them is the puzzle.
- `Outcome.tsx`: the debrief (requirements per step, validity gate, slate answers with hours as hh:mm, prediction,
  misconceptions, stars, working), `StepWhy` (attribution between steps), `RequestPanel` (a scripted pass report, or
  what failed, what is reopened, the reference offer, or the waiver) and `ChapterEnd` (decisions, reasons, stars).
- `lens.ts`: Guild or Real terms for band names, control labels (from the lexicon) and attribution stages; the
  choice is kept in the save's `player.lens`.
- `WyrmsightApp.tsx`: every graded puzzle plays through one loop; interval answers on the slate; locking passes
  `reopened_by` for a reopened decision, which starts with its old design; the ledger shows each locked choice.
- `state.ts`: the design under test is part of the reducer (`set` only while designing; kept on revise).
- Server: `/preview` adds the day's temperatures on the imager page; new `POST /attribution`; the `reference_choice`
  resolve (W40); the right prediction withheld until the estimate holds (W41).

Chapter 1 as played in the new e2e test (model 0.2.0.dev0): 1.2 at LWIR falls short at noon, MWIR holds; 1.3 with
05:30–07:00 holds (the engine's crossings are 06:06 and 17:17); the First Proving at LWIR holds at noon (51.9 km) and
dusk (17.9 km), and the debrief puts the 33.9 km drop on the drake's heat-mark; the lock fires the redeploy report
(51.9 → 26.7 km in the Steaming South, sky-drink −25.5 km); the chapter end lists the four decisions.

Checks run:
- Playwright: a new Chapter 1 test (1.2 miss and pass, 1.3 window, Proving, Lens toggle, redeploy report, chapter
  end, reload resumes at Chapter 2), with axe on the debrief, the request and the chapter end. 40/40 pass.
- pytest: preview's day curve, step attribution, `reference_choice` (judge and a loader error), the withheld
  prediction, `/attribution`. Full pytest: 748 passed, 5 skipped. Node reducer tests: 12.
- Screenshots: /mnt/project-files/wyrmsight/ch1-*.png.

Follow-ups noted:
- Chapter 2 plays through the same loop but is not checked in the browser, and 2.1–2.3 and the Second Proving still
  have no prediction `resolve`.
- The first preview of an imager puzzle takes about 2.5 s (later ones are cached); task 10.

### Task 9 results: saving, replay and regrade (2026-12-13)

What was built:
- Ledger entries keep the slate answers that passed (`/lock` stores them), and the regrade re-judges estimate puzzles
  with them; only entries without answers are skipped (W43).
- The view replays every save it adopts through `POST /replay`: the browser's own save at startup and an uploaded
  save file ("Load save"). The server validates it and regrades when the engine differs. A regrade shows "The guild's
  measurements have changed" with what moved, what was not re-judged and any Proving lost, then the change request.
  A lost Proving now also moves the save's position to the reopened decision. A save that cannot be read is reported
  and the game falls back to a new one without overwriting the stored copy.
- The puzzle in progress autosaves to `position.draft` on every step; a reload resumes it (prediction, design, slate,
  hint count, working shown). "Download save" includes the draft.

Checks run:
- pytest: answers regraded and kept through the save file, the draft round-trips and a malformed one is refused, `/lock`
  stores answers, a lost Proving moves the position. Full pytest: 751 passed, 5 skipped.
- Node: the reducer's `resume` (mid-test-fire returns to design; an uncommitted prediction resumes at predict; another
  puzzle's draft is ignored). 13 tests.
- Playwright: reload mid-puzzle, download, start over, load the file back, a junk file, a forced engine change
  regraded on load with axe, and a second reload that no longer regrades. 41/41 pass.

### Task 10 results: Chapter 1 polish (2026-12-13)

Latency (this container, two cores, Chapter 1 through the API with the test client):

| Call | Before warm-up | After warm-up | Budget |
| --- | --- | --- | --- |
| First preview of the session (1.2) | 2.8 s | 0.19 s | hidden |
| Preview, 1.3 at a new hour | – | 0.31–0.33 s | 1 s |
| Preview, First Proving (two steps) | – | 0.28–0.39 s | 1 s |
| Judge, First Proving (two steps) | – | 0.14 s | 2 s |
| Lock, First Proving, redeploy re-run and reported | – | 0.58 s | 2 s |
| Lock, 1.2, no request | – | 0.09 s | 2 s |

`tests/test_latency.py::test_wyrmsight_budgets` enforces the preview, judge and lock budgets with the suite's 2×
margin, from empty caches plus the warm-up. The view calls `POST /warm` for the current chapter once (W44).

Story pass (Prologue and Chapter 1):
- The crossover lesson said the drake "stays near the same temperature" while the rock heats and cools. The engine
  says the opposite: on 1.3's roost the scales swing 283–336 K and the rock 289–319 K. The text now says the scales
  heat and cool faster than the rock, warmer by day and colder by night, and `test_ch1_crossover_lesson_claims` checks
  all three claims against `engine.diurnal`.
- The First Proving's dusk step (19:18) sits on the grass crossover, which is why its contrast goes negative there.
  The text was already right; the plot note from task 8 explains the sign.
- The other Chapter 1 and Prologue claims were checked against the engine numbers shown in the game and hold.

Fresh-reader walkthrough (Claude reading each screen as a newcomer, from the screenshots; not the human playtest):
- Fixed: the player was never told what reach the Marshal needs. The brief now shows the requirement
  ("The Marshal needs: sighting reach of at least 12.4 km at every step (noon, dusk)"); `/puzzle` returns it.
- Fixed: 1.3's slider was labelled "The crossing hour" (W45).
- Noted for the human playtest: whether 1.2's live preview makes the choice too easy (it shows both reaches before the
  test-fire); whether "Glow-colour" reads clearly as the band before the Lens is found; whether the stage table
  ("the rest is how the stages interact") is understood; how long Chapter 1 takes.

Checks run: full pytest 753 passed, 5 skipped; Playwright 41/41 (the Chapter 1 test now checks the requirement line
and the hour label); Node 13.

Still open for Chapter 1 1.0: the three-person playtest with a fresh-reader check, which needs people. Chapter 2 is
outside Chapter 1's 1.0 (its screens are unchecked and its predictions have no `resolve`).

### UX rework item 1 results: one task per screen (2026-12-13)

- The puzzle slate is now a workbench. On the left is the working material: the equation cards the answers actually use (`in_use` in `/api/wyrmsight/puzzle`, true when the card's formula is one of the answer metrics) and the method. On the right are the answer boxes, the calculator, hints and Test-fire. Below 900 px it is one column, so the answer boxes come straight after the table. On entering the design, the workbench scrolls to the top once.
- Cards that are not in use, and the spectrum plot, sit in a collapsed "Other reference" section.
- The slice table shows only the rows that overlap an answer band, plus one row either side. "…" rows mark the gaps, and a "Show all 19 slices" toggle brings back the rest.
- Once committed, the prediction collapses to one line ("Your prediction: …").
- The "read it off the plot" Peak column is gone where no peak is asked. The 1.1 slate plot has no table. The Prologue 0.3 comparison plot keeps only the band-share column (new `peak` prop).
- The Prologue steps use the same two-column layout, with cards first and a trimmed table.
- At 1440 px the page's main column widens to 1060 px.
- Tests:
  - New Playwright tests "UX 1" for 1.1. At 1440x900, slice rows 3, 4, 8 and 11, the card in use and both answer boxes are inside the viewport. Row 19 stays out until "Show all" is pressed. Other reference starts collapsed, and the page has no "read it off the plot". At 390x844, the answer boxes come within 250 px after the table.
  - Updated the two existing 1.1 tests for the one-line prediction and the collapsed plot.
  - pytest 753 passed, 5 skipped. Playwright 43/43.
- Left for later items: 390 px still overflows sideways (item 5). After a wrong answer the debrief sits below the workbench, out of view at 1440 (item 4's "Try again").

### UX rework item 2 results: predictions before information (2026-12-13)

- The slice table, the cards and the plot are not rendered during the brief or the prediction. A note under the
  choices says "Go by the story and what the Prologue taught".
- "What makes you think so?" offers up to four reasons (`predict.reasons`: id, text and note in the campaign YAML)
  plus a free line of up to 200 characters. Commit needs a prediction and a reason, and the disabled button says
  which is missing.
  - Each Chapter 1 prediction has three reasons. Every claim in their notes is checked against engine runs in
    `test_ch1_reason_claims`. For example, 1.2's "LWIR is larger up close, MWIR falls away more slowly", and
    1.3's "the drake is far warmer at noon, and several degrees apart at midnight".
- The judge takes `reason: {id?, text?}`. A reason never changes the grade.
  - The verdict returns the reason's text and the player's own words.
  - The note comes back only once the estimate holds, like the right choice.
  - The ledger entry keeps `prediction.reason`. `/puzzle` offers reasons without their notes.
- The debrief shows "You predicted" (with the reason) beside "The engine found", then what the working shows about
  the reason (W47).
- `predict: none` (W46) starts the design directly ("Start working"), and a reload resumes there. Valley Fog uses it.
- Tests:
  - pytest: test_ch1_reason_claims, test_every_ch1_prediction_offers_reasons,
    test_reason_kept_and_note_waits_for_the_estimate, test_predict_none_takes_no_prediction, and the API test
    test_reasons_offered_without_notes_and_kept_on_lock.
  - Node: a reason is required, it freezes with the prediction, and `none` resumes in the design.
  - Playwright "UX 2": no table, work area, plot or card, and no "each one-micron slice" text anywhere in the page
    source, before the commit. It also covers the reason and the side-by-side debrief before and after the estimate
    holds.
  - pytest 758 passed, 5 skipped. Node 15/15. Playwright 44/44 (after W47, the 7 affected Wyrmsight tests re-run).
- Not covered: Chapter 2's predictions have no reason options yet, so they get the free line only.

### UX rework item 3 results: a readable plot (2026-12-13)

- **Default view.** The spectrum shows each body's glow as a share of its own peak, so every curve reaches 1. The
  wavelength axis is linear from 0 to 25 µm, and widens if a shaded band reaches further. The y label is "Relative
  glow (peak = 1)".
- **Ticks and gridlines.** Ticks are plain numbers: every 5 µm, and 0 / 0.25 / 0.5 / 0.75 / 1. Gridlines are light.
- **True brightness.** "Show true brightness (log scale)" is off by default. It switches to the engine's radiance
  with a tick every tenfold, written out in full (0.1, 1, 10, 1,000). A one-line note under the plot explains
  whichever view is showing.
- **Legend.** Our own legend sits above the plot, wraps, and pairs colour with line style (solid, dashed, dotted,
  dash-dot).
- **Readout.** A line under the plot reads "Move over the plot to read a wavelength and its glow" until used. It then
  gives each body's value at the wavelength. It works with the mouse (the uPlot cursor) and with touch or pen
  (pointer events). The plot is focusable, so it also works with the arrow keys: 0.1 µm a press, 1 µm with Shift,
  Home and End for the ends.
- **Labels.** The plot's accessible label points to the table.
- **Peak dots.** Labelled dots ("peak 9.5 µm") show only once the peak step is done: in 0.2 after Check, then on the
  0.3 comparison plot and the 1.1 reference plot. The 0.1 lesson plot never shows them.
- Test: Playwright "UX 3".
  - The legend lists the three Prologue bodies. Relative glow is the default, with no peak dots before the step.
  - The tick labels are read from the uPlot instance, and none uses 1e notation. The axis labels and the 0-25 range
    are checked too.
  - All three curves reach 1 inside the range, and their peaks lie more than 20 px apart.
  - The readout works by arrow keys, Shift+arrow and a touch pointer event. The true-brightness toggle changes the
    note and the readout units. The peak dots appear after Check.
- Results: Playwright 45/45. After the final label fix (canvas text alignment), the UX 3 and Prologue tests were
  re-run and passed. pytest was not re-run: no Python changed since its 758-pass run.

### UX rework item 4 results: never penalise learning (2026-12-13)

- **Learning chapters (W48).** `chapter.learning` is a new key, set for Chapter 1. `judge.is_learning` covers the
  Prologue and the learning chapters. `insight_stars(..., learning=True)` always gives the third star, and no margin
  stars are given. The verdict carries `learning`, and `/puzzle` carries `learning` and `stars_note`.
- **Copy.** The debrief says "Seeing the working is free in this chapter". The star line reads "(finishing and a right
  prediction; hints and the working are free in this chapter)". No Ch0/Ch1 copy ties the working to a loss.
- **Stars rule.** The rule is shown once, as a note in the brief of the first starred puzzle (1.1). The hint rule is
  shown before it first applies (2.1).
- **Wrong-answer feedback.** `judge.slip` reads a wrong band share against the puzzle's slice table, rounded to 0.01 %
  as shown, and names what it is made of:
  - one row ("This equals the 3–4 µm row only");
  - a run of rows that misses or overshoots the band (nearest miss first, within two slices of the band's edges);
  - the other band's share;
  - a fraction typed where a percent was asked.
  Otherwise it says "Check which rows you added". It never gives the right number and never changes the grade. The
  Prologue shows it too.
- **Try again.** "Try again" replaces "Revise the estimate". It keeps the last try's feedback, and the working if it
  was shown (open), at the top of the slate beside the answer boxes. It also scrolls the workbench back into view. The
  debrief now scrolls into view when it arrives.
- **Tests.**
  - pytest `test_ch1_p1_feedback_names_the_slip` covers 8 slips, plus `test_learning_chapters_charge_no_stars_for_hints_or_working`
    and `test_stars_rule_is_noted_once_before_it_first_applies`.
  - Playwright "UX 4" checks that no Prologue or 1.1 page text ties the working or hints to a cost or a star. It also
    covers the slip, the debrief in view, the working kept open beside the boxes after Try again, and three stars
    after seeing the working.
  - Two older tests now expect the new star counts.
  - pytest 766 passed before those two expectations were updated, and their file then passed (44). Playwright 44/46
    before the same update; the 3 affected tests then passed.

### UX rework item 5 results: phone layout and tap targets (2026-12-13)

- **Header.** The header is now the title, the position line (it truncates with an ellipsis) and one "Menu" button
  (`GameMenu`). The menu holds the Guild/Real terms lens, the Prologue, Download save, Load save, Start over, and
  "Expert tools" (the Imager and IRST links; item 6 adds the landing page and the note). The menu closes on Escape,
  on a click outside, and after a choice. It is the same at every width.
- **Sideways overflow.** The overflow at 390 px came from grid items sized to their content (the card and the
  workbench). It is fixed with `min-width: 0`. Wide tables and display equations now scroll inside their own box.
- **Tap targets.** Every control in the Wyrmsight view is at least 44 x 44 px: buttons, links, text inputs, sliders,
  summaries and the focusable plot. Checkboxes and radios are 20 px boxes inside labels at least 44 px tall, and the
  scan counts the label as the target.
- **Plot controls.** On screens up to 600 px, "Add a body" and "Shade a band" are separate rows stacked vertically.
- **Tests.**
  - Playwright "UX 5" at 360, 390 and 768 px checks `scrollWidth <= innerWidth` and finds no visible control under
    44 x 44. It runs on Prologue steps 1-3 and on 1.1 at the brief, with the menu open, at the prediction, the design
    and the debrief.
  - A second test checks that the header has one button and no links, and that the plot controls stack at 390 px.
  - The existing tests now open the menu first.
  - Playwright 50/50. pytest was not re-run: no Python changed since item 4.

### UX rework item 6 results: expert tools (2026-12-13)

- `/` is now a landing page (`Landing` in App.tsx) with two choices. **Learn it: Wyrmsight** goes to
  `?view=wyrmsight`; it is a large card and has focus on load. **Explore the engine** offers Imager
  (`?view=imager`) and IRST (`?view=irst`), with a one-line description.
- The imager now lives at `?view=imager`. Old imager share links (`/#c=...`, a bare hash) still open the imager.
  The imager's and IRST's own page switches point at `?view=imager`.
- Imager and IRST are off the Wyrmsight header. They sit under "Expert tools" in the menu with the note "The
  engine's own pages, with every control and no story. Your game stays saved here."
- The README describes the landing page and the view addresses.
- Tests:
  - Playwright "UX 6": the learn card is focused, one click reaches the Prologue, and the Wyrmsight header has no
    links. The menu's Expert tools carry the note and the new addresses. `?view=imager`, `?view=irst` and an old
    `/#s=7` link still open the engine pages.
  - axe runs on the landing page in light and dark.
  - The imager tests now open `?view=imager`; their default URL is the only change.
  - Playwright 53/53, plus the UX 5 and UX 6 tests again after a link-style fix. pytest was not re-run: only the
    README changed outside web/, and no test reads it.

### UX rework item 7 results: orientation and safety (2026-12-13)

- **Chapter map.** The header's place line ("Chapter 1 · 1.1 …  ▾ Map") is a button that opens a chapter map. The
  Prologue and Chapter 1 are open. A later chapter opens once the previous chapter's Proving is in the ledger;
  until then it says "Unlocks when you lock {Proving}, the Proving at the end of Chapter {n}." Each chapter shows
  "locked in", "you are here" or "ahead" per puzzle. "Back to your puzzle" closes it.
- **Ledger.** It is hidden in the Prologue (one column there). When empty it explains itself (W49 for the wording).
- **Start over.** It is in the menu only and opens a confirmation that names what is lost: the count of locked
  decisions, the draft or your place in the chapters, and any open requests. It says Prologue progress stays. It
  offers "Download save first", "Start over" (styled as dangerous) and "Cancel".
- **Disabled buttons explain why.** Test-fire: "Fill in both answers to test-fire." (and the one-answer, every-answer
  and choose-a-design forms). Lock: "Write your reason in one line to lock." Prologue check: "Fill in all three
  answers to check." Each note is tied to its button with `aria-describedby`.
- Tests:
  - Playwright "UX 7": the map opens from the title, Chapter 2 shows its unlock condition, the Prologue has no
    ledger, the empty-ledger note shows in Chapter 1, the why-notes appear and clear, and Start over asks first,
    names the locked decision, cancels cleanly and offers the download.
  - Every older test that starts over now confirms. The UX 5 header test counts the place button. The saving test
    now waits for the autosave before reloading (it raced on a slow run).
  - Playwright wyrmsight spec 20/20.

### UX rework item 8 results: equation cards (2026-12-13)

- Every reference card now reads, top to bottom: the words (what to do with the equation), the equation, one line
  with numbers put in, and the symbols, each set in TeX exactly as it appears in the equation.
- **The numbers line** (`teaching.substitution`) puts the puzzle's first numbers in and never the result. In a
  puzzle (and in its hint ladder) it takes the first answer whose arguments fill the formula, then the method, and is
  labelled "With this puzzle's numbers". For example, 1.1's peak card shows 2897.8 µm K over 305 K, and its band card
  shows f(3–5 µm) = f(3–4) + f(4–5) at 305 K. Lessons and cards shown on their own use the worked example's numbers,
  labelled "For example". Each formula has its own line writer (`SUBSTITUTIONS`).
- The symbols in equations.yaml are now written in TeX. The loader reports a symbol that is not written as it appears
  in the equation's `latex`.
- Tests:
  - `test_every_equation_card_has_four_parts` (test_content) checks every card everywhere it is served (puzzle, hint
    ladder, lesson, on its own). Each must have all four parts, symbols that appear in the equation, puzzle numbers in
    a puzzle, and no form of the result on the numbers line.
  - `test_card_substitution_uses_the_puzzles_first_number` checks 1.1, 0.3 and a card shown on its own. A broken-content
    case covers the symbol check.
  - Playwright "UX 8" checks the order on the 0.2 and 1.1 cards, the 305 K line, the 3–4 slice, and no percent on the line.
  - pytest 771 passed. Playwright 53 passed, then 2 dark-theme axe failures on the new label's contrast. After the fix,
    the axe tests and UX 8 passed (5/5).


### Fix: Prologue 0.1 seemed to do nothing (2026-12-13)

- The temperature slider was disabled until "Add a body" was ticked, so dragging it did nothing. Now dragging the
  slider adds the body, and typing a band edge shades the band.
- 0.1 has a "Try it" list under the plot: add a body, show true brightness, shade a band. Each item ticks off when
  done. The lesson text points at the list, because since UX item 3 the default relative view hides "a hotter body
  glows more". The table shows the peak of the learner's own body (the story bodies' peaks are still 0.2's question).
- Test: Playwright "Prologue 0.1" fails on the old slider and passes now. pytest (wyrmsight) passed, and Playwright passed 56/56.

### Fix: no "engine" in what a player reads (2026-12-13, Zach's playtest)

- Player-facing text no longer says "engine". The changes:
  - "the engine says" became "the exact answer is".
  - "The engine found" became "What the working found".
  - The spectrum table's caption became "Worked out exactly from the glow curve".
  - "The engine is working…" became "Working it out…".
  - The landing page and the menu now say "the simulator".
  - The working's "Computed by irsense.engine…" line shows only under the real-terms lens.
- Test: Playwright "plain words" reads the landing page, the Prologue, the menu, and 1.1 with a wrong answer and every
  section open. It fails if "engine" appears.

### Playtest fixes: ledger off the screen, 1.3's prediction note (2026-12-13)

- Ledger: W50. There is no ledger panel; the game page is one column throughout. Lock is one button, "Lock it in and
  go on". The chapter end lists each puzzle with the choice made and its stars. Start over counts the locked-in
  puzzles.
- The prediction note no longer promises "the table" on every puzzle. It names what opens: the table (1.1), the plot,
  or the controls and their plots (1.2, 1.3, the Proving). It says "what you have learned so far" instead of "what
  the Prologue taught".
- Tests:
  - API: `test_lock_needs_no_rationale`.
  - Playwright 1.1: no ledger and no reason box; the save keeps the prediction's reason; the prediction note names
    the table. Chapter 1: 1.3's note names the controls, and the chapter end lists the choices.
  - Playwright: 55 of 57 passed, then the 2 failures (old expectations) passed after the fix. pytest (api) passed 22.

### Chapter 2 task 1 results: play it through, fix what breaks (2026-12-17)

- **Playthrough.** I played Chapter 2 in the browser from a save with Chapter 1 locked. It found:
  - Valley Fog showed "Read the pd plot." with no plot, and its test-fire crashed the page. The ratio answer had no
    working, an empty object, which the debrief read as working.
  - The chapter lessons never appeared (W53). This was in Chapter 1 too.
  - No Chapter 2 prediction was resolved (W51), and 2.1's question was always yes (W52).
- **Valley Fog.** The IRST step now carries its Pd curve in previews, not in verdicts. A page-plot method draws the
  Pd of each step against range with the 0.9 line. The ratio has working: both reaches and the division.
- **Reasons.** 2.1, 2.3 and the Second Proving offer three reasons each, with notes checked against the engine
  (`test_ch2_reason_claims`):
  - 2.1: MWIR 26.8 km and LWIR 19.2 km in the Steaming South; MWIR 51.7 km and LWIR beyond 55 km in the Frostmarch;
    the gain is mostly sky-drink.
  - 2.3: the reach is 24.1 km at 3 km and 40.6 km at 12 km, mostly sky-drink.
  - The Proving: the Steaming South is the harder sky.
- **Smaller fixes.**
  - The guild gloss for sky-drink is now "the air drinking or scattering the glow on the way". The fog lesson says fog
    scatters rather than drinks.
  - Design radio choices have a gap between them.
- Tests:
  - pytest: `test_ch2_predictions_are_decided_by_the_engine`, `test_ch2_reason_claims`,
    `test_every_graded_prediction_offers_reasons` (every graded prediction has reasons and a resolve) and
    `test_valley_fog_shows_its_working`. Three broken-content cases cover the new resolve kinds. Four old 2.1
    judge calls now predict MWIR.
  - Playwright: a new "Chapter 2" test plays the lessons (once, plus read again), 2.1 to 2.3, the Proving and the
    chapter end. The Chapter 1 test reads its two lessons.
  - pytest 779 passed; Playwright 58/58.
- Known, fixed in the next commit (3dc9352): the chapter end showed 2.3's choice as "6000" without its unit. Design puzzles show the
  prediction's answer after a failed test-fire, because they have no estimate to hide it behind (as in Chapter 1).

## Wyrmsight Chapter 3: Darkglass (plan, 2026-12-18; built 2026-12-19, results below)

Zach asked to "build the next sections". After slice one comes Chapter 3, Darkglass (optics), from the game design
doc. That doc says Chapter 3 is only "partly" gradeable today. Optimize puzzles reward unrealistic optics (the "free
lunches"), so the doc's order of work puts game-layer design rules and the validity gate first. Nothing here changes
the physics engine. Like slice one, it is one task at a time, each reviewed.

Proposed tasks:

- [x] **C3-1 Economy and design rules.** Add `wyrmsight/economy.yaml` and `economy.py`, from the technical doc's
  module layout. The rules close the optics free lunches:
  - a wavefront-error floor that rises as the f-number falls and the aperture grows;
  - optics transmission set by element count;
  - jitter set by gimbal grade;
  - cold-shield efficiency set by the detector and dewar.
  The judge applies them before the engine runs. The verdict's `imposed` list (empty today) shows what was imposed.
  Every rule is labelled a rule of thumb. The loader validates the file, and tests check each rule at its limits.
- [x] **C3-2 SWaP-C and the carry limit.**
  - Weight, power, size and cost for each design. Optics mass grows roughly with aperture cubed. A cooled detector
    adds a fixed weight and power.
  - The dragon's carry limit is a requirement the judge checks.
  - Thrift stars against a chapter budget. The loader already refuses `stars.thrift` without the economy.
  - The UI marks every SWaP-C number with a coin icon, so none is mistaken for an engine result.
- [x] **C3-3 Chapter 3 content.**
  - Lessons: aperture and diffraction; IFOV against FOV; the f-number.
  - Three puzzles and the Third Proving: Pd 0.9 at the Chapter 2 range under an aperture limit set by the carry
    weight. Proposed:
    - 3.1, an estimate: the diffraction spot against the pixel pitch, 2.44 λ F#, a pure calculation with an equation
      card.
    - 3.2, choose an aperture under the carry limit.
    - 3.3, a focal-length trade between coverage and reach.
  - Reasons and resolves as in Chapter 2, and every number frozen by `solve`/`freeze`.
  - The game design doc's Chapter 3 change request, "Night raids begin", which adds 03:00 and the dusk crossover to
    every Proving and can reopen Chapter 1's band.
- [x] **C3-4 Screens and playthrough.** Chapter 3 in the browser, any optics plot it needs (spot size against pixel,
  reach against aperture), a full Playwright playthrough, and phone checks.

Open questions for Zach:
1. The game design doc wanted slice one playtested by three people new to infrared before Chapters 3–7 are written.
   That playtest has not happened.
2. The technical doc asks for a classroom-mode decision before Chapter 3 content: if instructors need to see ledgers,
   saves move server-side. Building C3-1 and C3-2 first does not depend on it. C3-3 does.
3. The puzzle list for Chapter 3 is mine (the doc gives only the area and the Proving).


### Chapter 3 results: Darkglass (2026-12-19)

Zach chose to build Chapter 3 now, alongside the flaky-test fix, and decided Wyrmsight stays single-player with local
saves (open question 2 above: no classroom mode). One PR, two commits: C3-1 to C3-3 (game layer and content), then
C3-4 (screens and playthrough).

- **C3-1 design rules.** `wyrmsight/economy.yaml` and `economy.py`. Four rules, each with a player-facing line and
  labelled a rule of thumb: a wavefront-error floor `0.05 (D/50 mm)^0.5 (4/F#)` waves; transmission `0.96^elements`
  with elements set by the F-number (5 below F/1.4, 4 below F/2, 3 below F/4, else 2); jitter from the gimbal grade
  (plain 15, steady 5, fine 2 µrad; Chapter 3 flies steady); and a cooled detector's cold stop at F/2, which clips
  faster glass to `f/2` and sets the cold-shield efficiency by geometry, `(1 − 1/(4·2²)) / (1 − 1/(4F#²))`. The judge
  applies them before every engine run (verdict, preview, prediction resolves, attributions, solve, change requests)
  and returns them as `imposed`.
- **C3-2 SWaP-C and the carry limit.** `economy.price` gives weight, power, size and silver by part: glass
  `840 kg/m³ × elements × D³` (so twice the width is eight times the glass), barrel `1 kg/m × f`, body, frost engine
  for a cooled crystal, gimbal. `carry_check` holds the weight against the drake's limit (copper drake 6 kg). A design
  over the limit fails, and solve's `at` rule adds the nearest too-heavy design that meets the reach as a second
  must-fail. Verdict and preview carry `swapc` and `carry`; the puzzle brief names the carry limit.
- **C3-3 content.** Three lessons (The Blur of Light, The Weight of Glass, Wide or Narrow), concepts diffraction,
  f-number, swapc and ifov-fov, the equation card `d = 2.44 λ F#` (2.44 computed from Bessel J₁'s first zero), four
  lexicon terms, and the setting `darkglass-watch` (step-stare over a 90° × 6° sector, 13–90 km, inside the envelope).
  - 3.1 The Blur Spot (estimate): the old 25 mm, F/12 glass at 4.2 µm, from a data sheet (new method kind
    `spec_sheet`, checked against the reference ledger by `test_chapter_three_numbers_match_the_design`); the
    prediction "smaller or bigger than a pixel" is decided by the exact spot (123 µm) against the 15 µm pitch.
  - 3.2 Wider Glass (optimize, aperture 30–120 mm): reach ≥ 65.7 km over the Steaming South, frozen at 70 mm;
    reference 70 mm, must-fail 60 mm (short) and 100 mm (6.52 kg, over the carry limit). Prediction: how much heavier
    is the glass at twice the width (about 8 times), decided by the economy.
  - 3.3 Wide or Narrow (optimize, focal length 100–500 mm): reach ≥ 64.6 km, frozen at 200 mm; reference 200 mm,
    must-fail 150 mm. The reach peaks near 250 mm and falls for longer glass; the search time grows from 3 s to 58 s.
    Prediction: the search time grows with focal length, decided by the engine's revisit time.
  - The Third Proving: both skies with the locked band, height, lens width and focal length, reach ≥ 64 km (reference
    rule) and the carry limit.
- **C3-4 screens.** The Quartermaster's ledger (`Economy.tsx`): a coin on every SWaP-C number, a carry bar, where
  the weight goes, and the rules imposed with the values they replaced; on the bench it updates with the design and
  the reach table gains the search time. Lens sizes read in millimetres on the slider and the chapter end. The step
  comparison now says when it compares signal in dB because a reach runs past the sweep (it said km before).
- **Tests.** `tests/wyrmsight/test_economy.py` (21: rules at their limits, broken files refused, weight scaling, the
  carry check, the judge's new fields, slice-one chapters impose nothing); content and fairness tests cover Chapter 3;
  e2e "Chapter 3" plays it through in the browser with axe checks, and "Chapter 3 on a phone" checks the ledger fits
  390 px. pytest 808 passed (5 skipped); Playwright 63/63 (the known "saving: a reload" flake passed on re-run).

**Deviations.**
- **W55.** The Third Proving asks for more than "the Chapter 2 range" (game doc): the old 25 mm glass already meets
  31 km, so there would be no decision. The Marshal now wants a sector searched further out; every value is frozen
  from the reference design.
- **W56.** The carry limit is a price-list number in `economy.yaml` (a game rule, like a cost), not a requirement
  frozen by solve. The judge checks it, and solve treats an over-limit design as failing.
- **W57.** Thrift stars are not built: they need a chapter budget, and the loader still refuses `stars.thrift`.
- **W58.** The change request "Night raids begin" (03:00 and the dusk crossover in every Proving) is not built yet.
- **W59.** The design rules apply only in chapters marked `economy: true` (Chapter 3 on), so the slice-one grades
  stay as frozen. To keep Chapter 2's Proving on its own glass after Chapter 3 locks new optics, the settings
  `aerie-patrol` and `high-patrol` now pin the old 300 mm focal length (the default, so no Chapter 1–2 value moved).
- **W60.** New content vocabulary: method `spec_sheet`, metric `airy_diameter_um`, resolves `compare_answer` and
  `swapc_scale`, and `trend` may resolve on `revisit_s`.
- **W61.** UX item 8's substitution line shows 3.1's own numbers (`2.44 × 4.2 µm × 12`), so the calculation that
  remains is the multiplication; working out F/12 and 4.2 µm is done for the player by the card. Kept for
  consistency with item 8; worth watching in the playtest.

### Fix: the insight-stars line says which star is missing (2026-12-19, Zach)

- The debrief read "Insight stars: ★★☆ (finishing, a right prediction, no hints)". That listed the three rules, so a
  player with two stars read it as a list of what they had done.
- The line now marks each rule ✓ or ✗, for example "✓ finished · ✗ prediction not right · ✓ no hints". In a
  learning chapter the third rule reads "hints are free in this chapter", and a puzzle with nothing to predict says so.
- On the live site, main at f10f8a7 has no Chapter 2 resolves, so a Chapter 2 prediction can never count there. That
  is fixed by 7aa933d, which is not yet on main.
- Test: the Chapter 2 Playwright test checks the 2.1 line. Wyrmsight Playwright 24/24.

### Art B1 results: the Aerie at dusk above the Prologue and Chapter 1 cards (2026-12-19)

- Source: Zach's generated painting `b1-aerie-candidate-b-open-sky.jpg` (1680 × 720, one flat image, not the brief's
  5120 × 2160 parallax layers). Converted to WebP at 1680 and 840 px wide (q 82): 84 KB and 29 KB, served from
  `web/public/wyrmsight/art/backdrop/`.
- `Backdrop.tsx` maps chapters to scenes (Prologue and Chapter 1 use `aerie-dusk`). The strip shows above the Prologue
  and puzzle cards only, not over the map, Start over, debriefs, requests or the chapter end. It is decoration
  (`aria-hidden`, empty alt) and carries no simulator result.
- Sky: the painted sky runs grey to tan, so a colour-blend gradient washes it toward the brief's dusk violet above and
  ember at the horizon, fading out before the ledge.
- Crop: desktop strip 1060:250, centred. Phones (≤600 px) use 16:9 shifted right (object-position 84% 70%) so the
  brass instrument tower, about 77% across the painting, stays in view; the left doorway is partly cut there.
- Not done yet: no heat region mask, no noon or night skies, no parallax layers (the brief asks for all three).
- Tests: Playwright `art B1` (scene shown in Prologue and 1.1, hidden on the map, the tower inside the phone crop).
  Playwright 56 of 58 passed in the full run; the 2 failures (the known "saving: a reload" flake, and UX 2) both
  passed when re-run, and repeated runs show they fail on the server's 429 compute queue under parallel workers,
  not on the art. pytest 772 passed, 5 skipped.


### Art D1, L1 and the wings-raised drake results: Chapter 1 scenes (2026-12-19)

- Sources (Zach's generated art, project files `wyrmsight/art/incoming/`): `d1-perched-wings-folded.jpg`,
  `d6-candidate-wings-spread.jpg`, `l1-lens-frame-round-v2.jpg`. Cut out from their grey backgrounds with rembg
  (isnet-general-use) as a local step; light-grey shadow fringe under the claws removed. Masters, the D1 heat mask and
  the L1 aperture mask are in project files `wyrmsight/art/incoming/{drake,lens}/`. Shipped as WebP (q 82): about
  400 KB in all for this batch, so Chapter 1 art is about 515 KB with B1 (budget 3 MB).
- Scene strip (`Backdrop.tsx`): through Chapter 1's puzzles the perched drake stands on the Aerie ledge facing the brass
  tower (not in the Prologue). The chapter end shows a taller strip with the wings-raised drake. Both are decoration
  (`aria-hidden`, empty alt).
- Heat-glass (`HeatGlass.tsx`): once 1.1's estimate holds, the debrief shows the drake through two lens frames, one per
  band. The view is game-rendered (art brief, section 1): D1's silhouette mask filled with a white-hot grey from
  #0B0B10 (cold sky) to #FFF4DC, linear in the simulator's exact band share, both glasses on one scale (the larger
  share is white). At 305 K the Middle Glow drake sits at about 5 % (rgb 24, 23, 27 on sky 11, 11, 16): dim but
  visible. Not shown on a wrong answer, since the exact shares stay hidden until the estimate holds. Screenshot
  pixels match the computed greys, and the brass sits outside the aperture, so it does not tint the reading.
- Deviation W54 (W51-W53 are taken by unpushed Chapter 2 work): the D6 slot ("banking three-quarter, in flight") is filled for now by the wings-raised standing pose,
  the only spread-wing art delivered. The brief's layered parts, pivots and per-part masks are not made yet.
- Tests: Playwright `art D1 and L1` (drake in the Chapter 1 strip only, heat-glass hidden on a wrong answer, two panes
  on one scale, white-hot fill) and the Chapter 1 test checks the wings-raised drake at the chapter end.


### Chapter 1 transitions results (2026-12-19, Zach: "full polished, professional transitions")
- One motion system (wyrmsight.css, "Motion"; motion.ts): 150 ms for controls and the menu, 260 ms for screens, steps and
  sections, 520 ms for the scene strip, the drake and the heat-glass, 70 ms stagger, one ease-out curve. Only opacity and
  transform move, things arrive and never leave on a timer, so nothing waits on an animation and the layout never jumps.
  Under prefers-reduced-motion every duration, delay and offset is zero, and scripted scrolling is instant.
- Screens (puzzle, lesson, map, change request, chapter end, Start over) fade up in place; Prologue steps fade under a
  steady header and nav. A new screen opens at the top of the page (a lock at the foot of a long card used to leave the
  next puzzle opening mid-page) with the focus on its heading.
- Within a puzzle: the prediction, bench, work, result, hints and the way on each arrive as they open; the debrief scrolls
  in smoothly; opened folds fade in; "Opening…" lines appear only when a load is slow.
- Scene strip: the painting fades in once loaded, the drake settles onto the ledge after it; at the chapter end the strip's
  drake raises its wings from lower down and the card's lines arrive in turn.
- Heat-glass: the lens comes up, then the view brightens from cold sky by the drake layer's opacity only, every pane on one
  curve, so the bands compare correctly at every frame and the end state is exactly whiteHot(level).
- Tests: e2e "motion" test (timings, focus, scroll to top, heat-glass end state, reduced motion); axe checks now wait for
  arrivals to settle (contrast would read a fading line as faint). pytest 779 passed; Playwright 61 (60 in the full run plus
  the known "saving: a reload" flake, which passes 3 of 3 alone).

### Chapter 1 UX features results (2026-12-19, Zach chose "All six")

A play-through of Chapter 1 at 390x844 and 1440x900 found six gaps; Zach approved all six.

1. **Know where you are.** The header reads "Chapter 1: The Heat of Wyrms · 2 of 4 · Brightest Is Not Best", or
   "Ch 1 · 2/4 · Brightest Is Not Best" (two lines at most) on a phone, where the puzzle name used to be cut off. Through a
   Proving's change request and the chapter's end it says "Chapter 1 … · complete" instead of jumping to Chapter 2. The
   landing page offers "Continue Wyrmsight: Chapter 1, Brightest Is Not Best" to a returning player, read from
   `wyrmsight.continue.v1` (written by the game, so the landing page doesn't load the game's code).
2. **Look back.** The chapter map shows each locked puzzle's stars and a "Look back" link to a read-only recap: the brief,
   the choice, and the debrief re-judged from the ledger entry against the ledger as it stood before that entry, so later
   decisions can't change it. Nothing can be changed there (W50 stands: the guild reopens decisions, not the player).
3. **Phone fit.** Once a puzzle is past its brief, the scene shrinks to a thin strip (`Backdrop compact`); the brief,
   lessons, Prologue and chapter end keep the full scene. A table caption no longer stretches a table past a phone's width
   (the First Proving's reach-by-stage table was cut off).
4. **Keyboard.** Enter in an answer box test-fires once every answer is in; Enter in the own-words reason commits the
   prediction; a "Skip to the puzzle" link is the first tab stop.
5. **Codex.** The copper drake's page (`GET /codex/copper-drake`) opens once Chapter 1's Proving is locked: from the chapter
   end, the map and the menu. It shows the glow curve, the peak, the share in each glow-colour and the "game assumptions"
   line. The breed's `note` is developer text (PLAN.md references), so the page writes its own lines from the figures.
6. **Trade study.** "Download your trade study" on the chapter end and in the menu (`POST /export/trade-study`). The export's
   header line now says "simulator" rather than "engine" (no player-facing "engine").

Tests: one new e2e test covers all six at 390 px, with axe on the codex, chapter end and recap. pytest 779 passed;
Playwright 62 (60 in the full run plus the known "saving: a reload" and "UX 2" flakes, which pass alone). Screenshots are in
project files wyrmsight/ux-ch1/after/.

### World map results (2026-12-19, Zach approved art M1 candidate A: "Save it and wire it in")

The painted world map (Midjourney, 1344 x 896, parchment) now heads the chapter map (`WorldMap.tsx`), as WebP at 1344 and
720 px in `web/public/wyrmsight/art/map/`. The master stays in project files art/incoming/.

- **Places.** The Aerie (Prologue, Chapter 1), the Steaming South and the Frostmarch (both Chapter 2; ids match
  regions.yaml). Each has a traced shape over its painted area (a pointer extra, `aria-hidden`) and a real button in a row
  under the map (the keyboard and screen-reader way in). Picking a place lights a soft blurred glow over it, shows one line
  about it, marks its chapters in the list below and scrolls the first into view. A ring marks every place set in the
  chapter you are in.
- **Readability.** The painting's own lettering is fake scribble, so names sit on solid dark chips placed on plain parchment
  or beside a shape. Locked places say "locked" on the chip and the button; their paint is not darkened (straight-edged
  tints looked crude).
- **Crop.** Desktop trims only the dark border; a phone (max-width 600 px) also drops the crowded right edge, keeping the
  compass, the Aerie and both regions. The slight tilt is left as part of the parchment.
- **Motion.** The ring settles in once (nothing loops, so the page settles for axe); under reduced motion it is instant.

Tests: the UX 7 map test picks places by shape and by button; the motion test checks the ring under reduced motion.
pytest 779 passed; Playwright 62 (61 in the full run plus the known "saving: a reload" flake, which passes alone).
Screenshots are in project files wyrmsight/map/.

### Fix: 2.1's prediction asks about the sky the bench judges (2026-12-19, Zach)

Zach: the prediction "talks about the frost land where the far glow is best" but the design asks for the wet, humid area
where the Middle Glow is best, so the two "weren't consistent". Confirmed from ch2.yaml: the prediction resolved
`best_at_step` at Frostmarch (answer LWIR), while the requirement is the reach of 22.7 km at the Steaming South only
(reference MWIR, must-fail LWIR).

- **W62. 2.1 predicts for the Steaming South.** The prompt is now "Which glow-colour will reach further in the warm, wet
  Steaming South?" and resolves at that step. **The right answer changes from the Far Glow (LWIR) to the Middle Glow
  (MWIR).** Changing the design target instead was not possible: both glow-colours pass 22.7 km in the Frostmarch
  (51.7 km and beyond 55 km), so there would be nothing to choose. The prediction now asks what the lesson teaches (warm
  wet air drinks more heat-light), what the hint asks ("which glow-colour loses less of it?") and what the bench tests.
  W52's point, that the best glow-colour depends on the air, moves into the reasons: one reason says the Frostmarch
  winner wins everywhere, and its note gives the Frostmarch numbers against the Steaming South ones. All the reason
  numbers are the ones `test_ch2_reason_claims` already checks (26.8 and 19.2 km; 51.7 and beyond 55 km; sky-drink).
  New reason ids: `wet-air-drinks-far-glow`, `frost-winner-everywhere`, `warm-place-far-glow`.
- **Saved drafts.** The choices stay MWIR and LWIR, so PR 11's check (is the pick still a choice?) would have kept a pick
  made for the Frostmarch question. A draft now also keeps the question it answered (`predictPrompt`), and a pick whose
  question was reworded is dropped on resume, so the player predicts again (the design is kept). A save from before this
  has no question; there a picked reason id that is no longer listed counts as a reworded question. One gap: an old
  in-progress draft whose reason was only typed, not picked, keeps its pick under the new question. Locked 2.1 decisions
  keep the insight stars they were given.


### Clarify 2.3 Climb Above It and add a sight-lines picture (2026-12-20, Zach)

Zach asked why higher is better: a longer slant range should mean more humid air to look through, and getting above
the haze should be like looking through a cloud, the same amount either way. Checked against the engine with 2.3's own
config (tropical air, 30 °C, 85 % RH, haze visibility 5 km, drake at 500 m): the water vapour (AFGL tropical profile,
scaled to the surface humidity) and the haze (boundary-layer aerosol with a 1.2 km scale height plus a free-troposphere
part with a 4 km one) both thin steadily with height and have no top. So it is not a layer to climb out of; the drake is
always in the thickest air. What changes is how much of the sight line runs through that thick air. At the same slant
range a line from 12 km drops through it steeply and a line from 3 km slants through it for much of its length; a
longer line from the same height is both longer and flatter, so it crosses more.

- **W63. 2.3's words follow the engine's air, and a picture follows the graded answer.** The lesson now says the air
  thins with height and has no top, that air near the ground counts for far more than the same length high up, and that
  climbing makes the line both longer and steeper (which wins "has to be tested", as before, so the answer is not given
  away). The nudge asks how much of the line runs through the thick, wet air, not only how long it is. The right reason
  "Climbing puts the wettest, haziest air below the patrol" was misleading (the drake is in that air at any height) and
  is now "From higher up, less of the sight line runs through the thick, wet air near the ground", under a new id,
  `less-in-the-wet`, so older saved drafts drop the old pick. The reason notes keep their checked numbers (24.1 and
  40.6 km; sky-drink) and now say why. The debrief shows a schematic (SightLines.tsx): two sight lines of the same
  length to the same low drake, bold where they cross the thickest air, over haze that fades out upward; no numbers, not
  to scale, alt text on the SVG and a caption. It shows only once the verdict carries the prediction's answer.
  Grading, requirement and solve are unchanged. `test_ch2_climb_path_claims` checks the claims against the engine.
  Screenshots are in project files wyrmsight/climb-pictogram/.

### Wording and layout sweep: Prologue, Chapter 1, Chapter 2 (2026-12-20, Zach)

Every screen of the Prologue and Chapters 1 and 2 was played through at 390 and 1440 px, light and dark, and read for
repeated lines, untaught words, labels, layout, plots and anything that gave an answer away. Teaching content, numbers
and grading are unchanged; 2.3 was left alone (another thread is rewording it). Fixed:

- **W64. A misconception waits for the estimate.** 1.1's misconception ("its emission peaks near 9.5 µm, in the Far
  Glow") showed on a missed estimate after a wrong prediction, right under "the answer shows once your estimate holds".
  The judge now sends it only when the answer is shown (estimate holds, or the working was asked for), as W41 intended.
- **2.2's breakdown waits too.** "Why the reach changes between steps" printed both reaches (27.9 and 5.15 km) on a
  missed Valley Fog estimate, which is the answer. An estimate's breakdown now shows once it holds.
- **Guild words in Chapter 1's reasons.** 1.2's and the First Proving's reasons and notes said MWIR and LWIR, which the
  guild lens has not taught yet (the choices read Middle Glow and Far Glow). They now say Middle Glow and Far Glow.
- **1.1's slate** asked for "a 305 K blackbody's emission between 3 and 5 µm"; it now asks for "a 305 K drake's
  heat-light in the Middle Glow (3–5 µm)", in the words of the brief.
- **Prologue 0.1** used kelvin in the plot's legend before saying what a kelvin is; that sentence now comes before the
  plot. The plot's note said "all three reach 1" with one or four curves, and "the table below gives the numbers" over a
  table that says "read it off the plot"; it now counts its curves and says the story bodies are left to work out.
- **1.2's reach plot** had no guide and a "Signal-to-noise ratio (size)" axis in guild words. It reads "Signal against
  the crystal's noise" in the guild lens and has a "How to read this plot" list like Valley Fog's.
- **1.3's debrief** named the `diurnal` explainer but nothing showed it. It now shows, folded under "Real physics".
- **The Second Proving's bench** was a brief and a Test-fire button. With nothing to set, it now lists the locked
  choices under test (Middle Glow from 2.1, 6000 m from 2.3).
- **Breakdown formatting.** "Most of that is sky-drink (the air drinking …) (-25.5 km)" stacked two brackets and showed
  "-0.0672"; it reads "The biggest part, −25.5 km, is sky-drink (…)" with one decimal and a true minus. "The sky behind
  the dragon" is "the sky behind the drake", like every other line.
- **Smaller lines.** "at Steaming South" reads "at the Steaming South step"; the chapter end shows ★★☆ like the debrief
  and map; the First Proving's brief no longer asks the player to "write down why" (the reason is picked at the
  prediction) or say "holds the drake at reach"; 1.2's brief no longer repeats the lesson's line word for word; the
  Steaming South report no longer points to a "debrief" that is not on the screen.

Tests: `test_misconception_waits_for_the_estimate`; the Playwright test "wording sweep" plays each fix.

### Chapter 3: the Lensgrinder's workshop (art B6) and a wording and layout sweep (2026-12-20, Zach)

Every Chapter 3 screen (three lessons, three briefs, the work benches, the debriefs, the Third Proving and the chapter
end) was played through at 390 and 1440 px, light and dark, as the Prologue to Chapter 2 sweep (W64) did. Grading,
numbers and requirements are unchanged.

**Art.** Chapter 3 showed only the world-map strip. Through Backdrop.tsx's SCREEN_BACKDROP (PRs 20, 22, 23):

- B6 the Lensgrinder's workshop (candidate A, upscaled; cropped to 7:3, WebP 1680/840 wide, 196/62 KB) over the three
  lessons and 3.1, named "The Lensgrinder's workshop" on the place chip (the map strip, where it still shows, names it
  too). The painting is dark and busy, so it stays a strip with no words on it but the chip; crops keep the lathe and
  the lens racks.
- 3.2 Wider Glass and 3.3 Wide or Narrow fly the glass over the Steaming South sector from the 6000 m patrol height
  locked in 2.3, so they show B5 the high patrol, chip "The Steaming South", as 2.3 does.
- The Third Proving flies both skies, so it shows the Second Proving's "both-skies" blend.

**Wording and layout.**

- **W65. 3.1 has a misconception.** A wrong "smaller" gets (once the estimate holds, W64): the blur spot is not the
  wavelength but 2.44 × wavelength × F-number; at F/12 it is about eight crystal grains wide, and only glass near F/1
  brings a Middle Glow spot inside one grain. `test_ch3_p1_claims` checks both claims from the puzzle's own data sheet
  with `airy_diameter_um` (8.2 grains; 12.2 µm at F/1 and 5 µm, under the 15 µm grain).
- **W66. Lexicon: "Lens width" and "Focal length".** The design doc's guild terms "Eye of the lens" and "Reach of the
  lens" labelled the 3.2 and 3.3 sliders, while every lesson, brief, data sheet and hint says "lens width" and "focal
  length", and "reach" is the sighting reach everywhere else (a "Reach of the lens: 200 mm" slider beside "Sighting
  reach 64.7 km" read as the same thing). The guild lens now shows "Lens width" and "Focal length"; the real lens is
  unchanged (Aperture diameter, Focal length).
- **Mentor roles in guild words.** The Quartermaster's "SWaP-C budget and margin" reads "Weight, power and coin", the
  Clockwright's "Jitter, stabilization and scan" reads "Steadiness and the sky-sweep" (both first speak in Chapter 3).
- **Stories no longer repeat the task or give the prediction away.** 3.1's story asked "how wide is its blur spot,
  next to one crystal grain?", which the brief and the prediction then asked again; 3.3's story said "a shorter focal
  length gives a wider view and a faster search", the answer to its own prediction; 3.2's repeated the lesson's "a wider
  lens sees further". Each now sets the scene and leaves the task to the brief.
- **The Third Proving's bench names what it tests.** It listed "70 mm, locked in Wider Glass · 200 mm, locked in Wide
  or Narrow": two bare numbers, and not the glow-colour and patrol height its brief names. The list now follows the
  Proving's `depends_on` (sent in the puzzle summary), across chapters, and labels each row: "Glow-colour: Middle Glow,
  locked in Thirsty Air … Lens width: 70 mm … Focal length: 200 mm". The Second Proving's list gains the labels too.
- **Phone layout.** "F-number" broke across lines as "F-" / "number" in the lesson, the reference card and the hints; it
  is written with a non-breaking hyphen. The coin ledger's numbers no longer wrap ("0.864" / "kg").

Not changed (judgement calls): 3.1's reference card shows the worked example with the puzzle's own numbers
(d = 2.44 × 4.2 µm × 12) from the start, as its `support: [card, worked_example]` asks, which leaves the slate a
multiplication; the Wing Marshal's role still reads "The customer".

Tests: `test_ch3_p1_claims`, `test_ch3_p1_misconception_on_a_held_estimate`; the Playwright test "Chapter 3 sweep"
checks the paintings, chips, labels, the misconception and the Proving's list.

### Chapter 3 loose ends: the "Night raids begin" change request; thrift stars stay out (2026-12-20, Zach)

From the Chapter 4 assessment: two Chapter 3 features in the game design doc were never built (W57, W58).

- **Night raids begin (W58 closed).** A scripted request in `requests.yaml`, `cr-night-raids`. It fires on Chapter 3's
  first lock (3.1) and adds 03:00 and the dusk crossover (19.3 h, the First Proving's own dusk) to every Proving: one
  step, "03:00", on the First Proving (it already has dusk), and four on the Second and Third ("Frostmarch 03:00",
  "Frostmarch dusk", "Steaming South 03:00", "Steaming South dusk"). No new numbers: the requirement on each Proving
  is unchanged and the hours come from the doc and the First Proving. Nothing in the engine changed.
  - On the reference path every locked Proving holds, so the request reports a pass on the First and Second Provings
    (LWIR at 03:00: 25.2 km against 12.4; the Second Proving's worst night step, Steaming South dusk, 31.5 km against
    31.0). The Third Proving is judged with its night steps from then on, and the reference design holds (64.7 km).
  - It bites where the doc means it to: patrol glass at LWIR flown at 8 km passes the Second Proving by day (Steaming
    South 31.1 km) but misses at Steaming South dusk (30.98 km against 31.0). The request then reopens 2.3 and 2.1
    with the old answers pre-filled; MWIR at the same height recovers it (tested). MWIR at the First Proving already
    fails at dusk, so the night step can't break a First Proving that passed.
  - The request panel shows one letter and its guild voices once, then a heading per Proving (React keys were the
    request id, which repeated). The letter is set over the Aerie at dusk (art B1).
- **W67. Night raids reopen the patrol glass too.** The doc says the request reopens the Chapter 1 band. Since W35 the
  Second and Third Provings fly the patrol glass, whose glow-colour is 2.1 and height 2.3, so Chapter 1's band can't
  move them. Zach chose (2026-12-20) "every Proving, reopen patrol choices": the request names the First Proving, 2.1
  and 2.3, and the engine still reopens at most two decisions at once, keeping only those that move the failing
  Proving. The loader now allows a request to name up to two decisions per Proving it adds steps to (it allowed two in
  all). Fires on 3.1's lock: the doc says "fires in Chapter 3", and 3.1 is the chapter's first lock (compare W13).
- **W57 stays: no thrift stars yet (Zach, 2026-12-20).** The docs name no chapter budget and don't say how the four
  SWaP-C ledgers combine. The doc's draft cut-offs (1.0, 0.8, 0.6 of budget) against the carry limit would give every
  passing Chapter 3 design two stars and none three, and in Chapter 3 only the lens width changes the weight, so a
  thrift star would echo the margin star. Revisit when Chapter 4 adds the cooler, the first real weight and power
  choice.
- **Cost.** Locking 3.1 re-runs two Provings with the night steps plus two attributions: about 8 s cold in this
  container (the 2 s lock budget is for a lock that fires no request; the test covers the First Proving only). A warm
  Second or Third Proving judge goes from about 0.5 s to 1.5 s (six steps instead of two).
- **Noted, not changed.** The Second Proving's breakdown compares its first step (Frostmarch, noon) with the hardest
  night step (Steaming South dusk), so it mostly shows the wet air, not the night. The breakdown always starts from a
  Proving's first step (requests._attribution).
- Tests: `test_requests.py` (night steps follow the ledger, the Third Proving judged at night, the LWIR-at-8-km save
  reopens 2.1/2.3 and recovers); content tests updated for the second request; e2e "Chapter 3" checks the request
  panel (two Provings, one letter, Aerie at dusk, axe), and the Chapter 3 sweep test continues past it.

## Wyrmsight Chapter 4: The Alchemist's Crystal (plan, 2026-12-21)

Zach: "Good enough to continue with chapter 4". The coordinator read this as approval for the engine work Chapter 4
needs (the readout model and the glowing-gas piece for the Ember wyrm's fire-breath), which breaks slice one's rule
that the engine must not change. So every engine change below is small, sits in its own module or behind a key that
is off by default (no existing number moves, the golden tests stay as they are), and gets a numbered entry under
Deviations when it lands. One task at a time, each reviewed, as before. Chapter 4 art is not approved, so the screens
use placeholders (the map strip and the Alchemist's portrait) and the art list below goes to Zach.

**What the engine can and can't do today (checked 2026-12-21, main fd2169d).**
- The IRST page models photon (cooled) detectors only: `IrstConfig.validate` refuses `detector.kind: thermal`, and
  Deviation 6 (Zach, 2026-12-11) scoped the web app to cooled photon imagers. The engine's microbolometer path (NETD
  at F/1) exists on the imager page only. An uncooled crystal on the IRST page is engine work.
- Dark current already scales with crystal temperature (`detector.dark_current_scale`, T³ exp(−Eg/kT)), so "how cold
  must the crystal be" can be taught with the photon model as it is.
- The IRST page has no well fill: integration is "auto" (half the well) and nothing flags an overflow. The imager page
  has both (`well_fill` and the amber "pixel saturates" flag). "Don't overflow at noon, don't starve at night" needs
  the IRST page to report the well fill.
- `detection.frame_rate_hz` is free up to 10 kHz on any format (the doc's free lunch); there is no readout model.
- The source is one grey body. There is no hot-gas emission, so the Ember wyrm's breath can't be modelled yet. The
  spectral grid is a 5 cm⁻¹ band model from 2.0 to 14.1 µm, so the CO₂ band at 4.3 µm and the H₂O band at 2.7 µm are
  on the grid, but line-by-line effects (the narrow absorbed line centre) can only be shown in a simplified way.
- The economy already prices a frost engine (1.2 kg, 15 W, 300 silver) for any crystal colder than 200 K, and every
  slice-one and Chapter 3 detector runs at 77 K. So Chapter 3's reference design (70 mm, 200 mm) already carries the
  frost engine: 4.76 kg of the copper drake's 6 kg, 33 W. The doc's go-back "the frost engine's weight pushes the
  dragon over its carry limit" can't fire as the economy stands (see question 2).

**Engine changes (each isolated; numbered as deviations when built).**
- **E1 Well fill on the IRST page.** `irst.evaluate` returns `well_fill` per range (background, optics glow and dark
  charge over the full well) and an amber "pixel saturates" flag, as the imager page does. No Pd changes. The game's
  judge, not the engine, fails a design whose well overflows (a game rule, like the carry limit).
- **E2 Readout model.** New `src/irsense/readout.py`: maximum frame rate from output count, pixel clock and the rows
  read (windowing), with integrate-then-read (period ≥ integration + readout) or integrate-while-read (period ≥ the
  longer of the two). New IRST detection keys, off by default, so today's free frame rate is unchanged unless a
  config turns the model on; when on, `irst.evaluate` clamps the frame rate and flags it amber. Unit tests at the
  limits and a confidence tag in `explain.py`.
- **E3 Glowing gas (Ember wyrm's breath).** New `src/irsense/plume.py`: a hot-gas source part with band emission at
  4.3 µm (CO₂) and 2.7 µm (H₂O), 900–1,200 K, emitting only while the wyrm breathes, added to the grey body. Off by
  default; tagged "illustrative" in `explain.py`. The atmosphere's absorption of the band centre comes from the path
  transmittance the engine already computes; the hot band is drawn wider than the cold air's absorption, so its wings
  survive the path (the "red spike"). Exactly how wide is a modelling choice and will be documented as one.
- **E4 Uncooled crystal on the IRST page (only if Zach chooses it, question 1).** Allow `detector.kind: thermal` on the
  IRST page, with noise from the bolometer's NETD (as the imager page does) and no well or dark current. This undoes
  Deviation 6 for the IRST page.

**Game-layer work (no engine change).**
- The judge fails an overflowing well and reports which step overflowed (noon) or starved (night, low SNR).
- Economy: crystal choices priced (frost engine by crystal temperature; none for an uncooled crystal), and whatever
  Zach chooses for the go-back (question 2) and thrift stars (question 3).
- The doc's Chapter 4 go-back, the frost engine's weight reopening the Chapter 3 lens width or the cooled/uncooled
  choice, as an emergent request through the existing request engine.

**Proposed tasks.**
- [x] **C4-1 Well fill and the drinking time (E1).** IRST well fill, the judge's overflow rule, tests. Unlocks puzzles
  4.1–4.2.
- [x] **C4-2 The crystal: cooling and the frost engine.** Crystal temperature (and E4 if chosen), economy prices,
  the go-back. Unlocks 4.3 and the request.
- [x] **C4-3 Readout (E2).** Frame rate from the readout; windowing as the way to go faster. Unlocks 4.4.
- [x] **C4-4 The Ember wyrm (E3).** The breed, its breath, tests that MWIR sees the breath and LWIR barely does, and
  that the band centre is absorbed over long paths. Unlocks 4.5.
- [x] **C4-5 Chapter 4 content.** Lessons (photon and thermal crystals; the crystal cup and drinking time; cold and
  dark current; reading the crystal out; the glow of hot gas), puzzles, the Fourth Proving, all numbers frozen by
  solve/freeze. Proposed puzzles (mine; the doc gives only the area, the decisions and the Proving):
  - 4.1 The Crystal Cup (estimate): from a data sheet, how many milliseconds of the noon sky fill the cup.
  - 4.2 Noon and Night (find the window): a drinking time that neither overflows at noon nor starves at 03:00.
  - 4.3 The Frost Engine (choose): how cold the crystal (or cooled against uncooled), against weight and power.
  - 4.4 How Fast Can It Read? (trade): frames per look against the window read out.
  - 4.5 The Ember Wyrm (predict, then choose): which glow-colour catches the fire-breath, and why the very centre of
    the breath's colour never arrives.
  - The Fourth Proving: both skies, noon and 03:00, the copper drake and the Ember wyrm, the carry limit, no
    overflow.
- [x] **C4-6 Screens and playthrough.** Chapter 4 in the browser with placeholders, any plot it needs (well fill
  across the day; the breath's spectrum against the air's transmission), the full Playwright playthrough, phone
  checks.

**Open questions for Zach (asked on decision cards, 2026-12-21).**
1. Does Chapter 4 teach cooled and uncooled crystals fully (needs E4 and undoes Deviation 6 for IRST), or cooled only
   with crystal temperature as the choice?
   **Zach, 2026-12-21: "Both, as a real choice".** E4 is in: uncooled crystals on the IRST page, built in C4-2.
2. The cooler-weight go-back can't fire because Chapter 3 already weighs the frost engine. How should Chapter 4 add
   weight? **Zach, 2026-12-21: "Weigh the boiler's fuel".** Chapter 4 adds a patrol length; the boiler's fuel for the
   design's power becomes weight (a game rule in `economy.yaml`), tuned so Chapter 3's reference design still fits.
   Built in C4-2.
3. Thrift stars (W57): add them now that the frost engine is a real weight, power and silver choice?
   **Zach, 2026-12-21: "Add, and backfill Chapter 3".** Thrift stars (closing W57) on Chapter 4 puzzles and on
   Chapter 3's, against a silver budget per puzzle; earlier Chapter 3 saves may show fewer stars after regrade.
   Built with the economy work in C4-2.

**Art needed for Chapter 4 (not approved; placeholders until it is).**
- C4 title card, "The Alchemist's Crystal" (Mirelle at her crystal bench; the style of C1–C3).
- A backdrop for the Alchemist's crystal-works (not in the art brief; Ch4 lessons and briefs).
- D9 Ember wyrm (the brief's P3 row): perched and breathing poses, with silhouette masks for the heat-glass, plus a
  separate breath-plume mask so the game can light the breath from the simulator's numbers.
- A frost engine and dewar prop (for the economy panel and the 4.3 card).
- The Chapter 4 chapter-end painting (like the Ch2/Ch3 end paintings, not in the brief).
- The Alchemist's portrait (M5) already exists.

### Chapter 4 task C4-1 results: well fill on the IRST page (2026-12-21)

- **Engine (E1, the first Chapter 4 engine change).** `irst.evaluate` returns two new arrays per range:
  `well_fill`, the source pixel's charge (background, optics glow, dark charge and the source's share of the signal)
  over the full well, as the imager page computes it; and `well_fill_bg`, the same for a background pixel beside it.
  When the source pixel overflows, an amber "pixel saturates" notice (keys integration time, auto fill, full well)
  says the model does not clip, as the imager page does. Nothing else in the result changed: no Pd, SNR or range moved,
  so the golden and IRST example tests are untouched.
- **Game layer.** A new step metric `background_fill_max` (IRST only; the imager keeps `well_fill_max`), the most the
  background alone fills the cup across the sweep. A puzzle requirement `background_fill_max <= 1` fails a design whose
  cup overflows, whatever range the unclipped model reports. It uses the background pixel, not the source pixel: a
  near drake that saturates its own pixel is still seen, but a sky that overflows every pixel leaves a blank frame.
  No content uses it yet (Chapter 4's puzzles will), so no frozen number moved.
- **What the numbers say (Third Proving reference design, 70 mm, 200 mm, Steaming South, frame rate 100 Hz).**
  - Middle Glow (MWIR) can't overflow at 100 frames a second: the background fills 19–34 % of the cup in the longest
    integration a frame allows (10 ms). Its reach rises with the drinking time, 43.6 km at 0.5 ms to 64.7 km at 10 ms.
  - Far Glow (LWIR) fills the cup about 50 times faster: the background overflows past about 1 ms (97 % at 1 ms,
    195 % at 2 ms), while the unclipped model would report a longer reach (52.3 km at 2 ms against 50.1 km at 1 ms).
    That is the "find the window" the doc wants, and the judge now fails it.
  - Noon (13:00) against 03:00 changes the background fill by only about 10–20 % here (looking down at ground from
    6 km). So "overflow at noon, starve at night" bites weakly in these skies; the stronger lesson is the glow-colour:
    a Far Glow crystal's cup fills in about a millisecond, a Middle Glow crystal's in tens. Puzzle 4.2 may lean on that
    instead; it will come back to Zach with the content task (C4-5).
- **Tests.** `tests/test_irst.py` (4 new: fill is charge over well and source minus background is the signal; fill
  scales with a fixed integration time and inversely with the well; auto integration fills the background pixel to
  its target; an overflowing well is flagged amber), `tests/wyrmsight/test_judge.py` (2 new: the requirement passes an
  unfilled cup and fails a full one; the metric is IRST-only). pytest 832 passed, 5 skipped. No screen changed, so
  Playwright was not run.

**Deviations.**
- **W68. The engine changes for Chapter 4 (E1 first).** Slice one's rule was that the engine must not change except
  `irst_attribution.py`. Zach approved the engine work Chapter 4 needs (2026-12-21, "Good enough to continue with
  chapter 4"). E1 adds two output arrays and one amber notice to `irst.evaluate`, and changes no existing output.
- **W69. The overflow rule reads the background pixel.** The game doc says "without overflowing the well"; the imager
  page's `well_fill` is the source pixel's. The judge's metric is the background pixel's (`background_fill_max`),
  because a saturated source pixel is still a detection and a saturated background is not.

### Chapter 4 task C4-2 results: the uncooled crystal, the boiler's fuel and thrift stars (2026-12-21)

Zach chose (decision cards, 2026-12-21): cooled and uncooled crystals as a real choice; the go-back by weighing the
boiler's fuel; thrift stars from Chapter 4 and backfilled to Chapter 3. He said "Go" after reviewing C4-1.

- **Engine (E4): an uncooled crystal on the IRST page.** `IrstConfig` now takes `detector.kind: thermal` (a
  microbolometer), only with a long-wave band inside 7–14 µm. For a thermal crystal `irst.evaluate` works in scene
  radiance instead of electrons, as the imager page's thermal path does: the noise is the NETD at F/1 scaled to the
  optics (`Detector.figures_of_merit`, unchanged) times the band's dL/dT, averaged over the frames of a look; the
  point source's signal is its share F of the aperture power spread over a pixel, `dL = F P / (A_pix Ω)` (the same
  étendue as the photon path). The bolometer's time constant sets the smear; there is no well, dark current, shot
  noise or integration time (those outputs are empty), and an amber "uncooled detector" notice says so. The synthetic
  look (`render_sky_image`) is drawn in electrons, so it refuses a thermal crystal. `irst_attribution` uses the same
  function (`irst.thermal_point_snr`), and reproduces `evaluate` exactly for thermal crystals too. The photon path is
  untouched: no existing number moved. The IRST explorer page still hides `detector.kind` (Deviation 6 stands for the
  explorer; only configs, such as the game's, can ask for a thermal crystal).
  - On Chapter 3's reference glass (70 mm, F/2.9) over the Steaming South: Middle Glow cooled 64.7 km, Far Glow cooled
    48.0 km, Far Glow uncooled 24.9 km (NETD 50 mK at F/1) or 28.3 km (30 mK). Going from cooled to uncooled Far Glow
    is attributed wholly to the sensor stage (and a little to blur, through the smear time).
- **Economy.** An uncooled crystal has no frost engine and no cold stop (so it may fly glass faster than F/2, which its
  NETD rewards, as the F² scaling makes fast glass matter). New `swapc.fuel.kg_per_wh: 0.005`: `price(..., patrol_h)`
  weighs the boiler's fuel for the design's whole power draw over the patrol. Chapter 3's reference design (33 W,
  4.76 kg) carries 0.66 kg of fuel on a 4-hour patrol, 5.42 kg in all, still under 6 kg. A cooled crystal's frost
  engine then costs 1.2 kg plus 0.3 kg of fuel.
- **Long patrols (the Chapter 4 go-back).** A change request may now carry `patrol_h`. Once it has fired, every carry
  check weighs that much fuel (`judge.patrol_hours` reads the ledger), and the request reports on every locked
  economy Proving. A Proving that fails only on weight lists it as `carry_kg` (weight against the limit), counts
  `limit / weight` in its margin so a reopen is ranked by whether it restores the carry limit, and skips the
  breakdown (there is nothing to split). Tested with a test request (`cr-test-patrol`): a 90 mm lens that fitted in
  Chapter 3 (5.74 kg) goes over with the fuel (6.40 kg), the request reopens the lens width first, and the reference
  70 mm recovers it; the reference path passes. The real request, with its Chapter 4 trigger and the crystal choice
  among what it reopens, comes with the content (C4-5).
- **Thrift stars (W57 closed).** `economy.yaml` gains `budgets` by chapter (weight, power, silver) and a puzzle's
  `stars.thrift` takes three falling cut-offs. A design's spend is its largest share of the budget (the ledger that
  binds); stars only for a design that passes. Chapter 3's budget is 6 kg, 60 W, 1,000 silver, so weight binds (its
  power never changes and its silver barely does), and 3.2, 3.3 and the Third Proving carry `[1.0, 0.9, 0.8]`: 70 mm
  earns three (4.76 kg), 80 mm two, 90 mm one. 3.1 is a calculation, so it has none. The verdict returns `thrift`
  (spend, the ledger that binds, the budget, the cut-offs); the debrief shows a coin-marked "Thrift stars" line with
  what the next star would take, and the chapter end counts them. Saves regrade on load, so old Chapter 3 saves gain
  thrift stars on their next load. In 3.3 every passing focal length weighs 4.6–4.8 kg, so its thrift is always three:
  the star only bites on the lens width.
- **Screens.** The Quartermaster's ledger names the fuel part; a change request that fails on weight says "the
  instrument weighs ... kg, over the drake's 6 kg carry limit".
- **Tests.** `tests/test_irst.py` (4: band rule, NETD and no well, the signal by hand, cooled beats uncooled and the
  look refuses), `tests/test_irst_attribution.py` (two thermal reproduction cases, cooled to uncooled is the sensor),
  `tests/wyrmsight/test_economy.py` (10: no frost engine or cold stop when uncooled, fuel by hand, the reference still
  fits, thrift shares and stars, broken budgets refused, Chapter 3 thrift by lens width, puzzles without thrift keep
  their stars), `tests/wyrmsight/test_requests.py` (3: patrol hours follow the ledger, the 90 mm go-back and recovery,
  the reference path passes), e2e "Chapter 3" checks the thrift line and the chapter count. pytest 854 passed,
  5 skipped; Playwright 76/76.

**Deviations.**
- **W70. An uncooled crystal on the IRST page (E4).** Reverses Deviation 6 for the IRST engine (not for the explorer's
  controls), on Zach's choice. Signal and noise are in radiance for a thermal crystal; the fields named `signal_e`,
  `bg_e`, `sigma_noise` hold radiance then (W m⁻² sr⁻¹ in band), as the imager page's `dN`/`sigma` already do.
- **W71. Fuel weight and long patrols.** The doc's go-back is "the frost engine's weight pushes the dragon over its carry
  limit". Chapter 3 already weighs the frost engine, so the weight comes from fuel for the design's power over a
  patrol length set by a change request (Zach's choice). 0.005 kg per watt-hour is a game number, tuned so Chapter 3's
  reference design still fits on a 4-hour patrol.
- **W72. Thrift is the tightest share of the budget.** The docs name no chapter budget and don't say how the ledgers
  combine; thrift here is the largest of weight, power and silver over the chapter's budget, with per-puzzle cut-offs.
  Chapter 3's budgets and cut-offs are game numbers, chosen so weight binds and the leanest passing lens earns three.

### Chapter 4 task C4-3 results: the readout limits the frame rate (2026-12-21)

Zach said "Go" after reviewing C4-2.

- **Engine (E2).** New `src/irsense/readout.py`: the readout time `rows read × columns / (outputs × pixel clock)` (no
  row or frame overhead, so a lower bound), the fastest frame rate `1 / t_read`, and the longest integration a frame
  allows: the frame period less the readout when integrate-then-read (`itr`), the whole period when
  integrate-while-read (`iwr`). A new IRST config section `readout` (mode `off`/`itr`/`iwr`, outputs 4, pixel clock
  10 MHz, window rows 0) is **off by default**, so no existing number moves. When on, `irst.readout_state` clamps the
  frame rate the whole chain uses (integration cap, looks per second for the false-alarm rate, scan timing) and, with
  a window, reads only those rows, so the field of view and the pixel count shrink with it. An amber "frame rate
  limited by readout" notice says how long the readout takes and what was asked for; the result carries a `readout`
  block. `irst_attribution` applies the same state and reproduces `evaluate` exactly; a readout change lands in the
  sensor stage. Confidence tags `readout` and `uncooled` added to `explain.py`. The readout keys show on the IRST
  explorer page with the detection controls (default off).
- **What it does to the default IRST design (640 × 512, 4 outputs at 10 MHz, 100 frames a second).** Reading the
  whole frame takes 8.2 ms. Integrate-while-read keeps the 10 ms integration (76.6 km); integrate-then-read leaves
  1.8 ms (75.4 km). Asking for 1,000 frames a second gets 122; integrate-then-read then has no time left to integrate
  and sees nothing. A 64-row window reads in 1.0 ms and runs at 977 frames a second, with an eighth of the field of
  view. That is the doc's "windowing as the way to go faster" and the free lunch it closes.
- **Not done here.** Nothing in the game turns the readout on yet: Chapter 4's puzzle 4.4 and its settings will
  (C4-5). The frame rate is still the player's to ask for; the readout only says what the focal plane can deliver.
- **Tests.** `tests/test_readout.py` (11: readout time by hand, both modes at their limits, clamping and windowing,
  off changes nothing, integrate-then-read shortens the integration, a clamp is flagged and the false-alarm rate
  follows the real rate, a window narrows the view, the attribution reproduces three readout cases, a readout change
  is the sensor's). pytest 865 passed, 5 skipped; Playwright 76/76.

**Deviations.**
- **W73. The readout model (E2).** As the game doc's "New physics needed" row describes, with no row or frame overhead
  (a lower bound on real circuits). It adds a config section to the IRST page, off by default.

### Chapter 4 task C4-4 results: the Ember wyrm's fire-breath glows (2026-12-21)

Zach said "Go" after reviewing C4-3.

- **Engine (E3).** New `src/irsense/plume.py`: a hot-gas area that glows in the CO₂ band near 4.3 µm and the water band
  near 2.7 µm. Each band is a Gaussian shape with emissivity `1 − exp(−depth)`; the CO₂ band has a narrow blue wing
  (20 cm⁻¹, above the 2,397 cm⁻¹ band head) and a wide red wing (110 cm⁻¹), the water band one 120 cm⁻¹ shape, all
  widening as the square root of gas temperature (reference 1,000 K). The IRST source gains `plume` (**off by
  default**), `plume_temperature_k` 1,000, `plume_area_m2` 2, `plume_co2_depth` 3 and `plume_h2o_depth` 1.
  `irst.source_intensity_nu` adds the plume to the grey body wherever the chain used the body alone, so transmission,
  blur, sensor and detection all see it; `irst_attribution` uses the same function and reproduces `evaluate` exactly,
  and a plume change lands in the source stage. An amber "illustrative plume" notice and a `plume` confidence tag in
  `explain.py` say the band shapes are illustrative.
- **The Ember wyrm.** New breed `ember-wyrm` in `breeds.yaml`: the copper drake's body (305 K, emissivity 0.9, 6 m²)
  plus a 1,000 K, 2 m² breath. IRST page only; on the imager page it is its body alone.
- **What it does (the test design, 25 mm glass at 3 km).** In the Middle Glow the breath lifts the SNR 3.6 to 6 times
  and the range at Pd 0.9 from 32.4 km to past the 55 km end of the range grid. In the Far Glow nothing moves (under
  1 %, and 32.4 km either way). Over 3 km of air the band centre (2,300–2,380 cm⁻¹) keeps under a thousandth of its
  light while the wings keep 41 %; at 10 km 16 %, at 30 km 3 %. That is the doc's "the air eats the centre of the
  band; the wings arrive".
- **First widths did not work.** With a 60 cm⁻¹ red wing and a 12 cm⁻¹ blue wing nothing survived the band model's
  air past a few km, so the widths were widened to 110 and 20. They are chosen, not fitted: recorded as W74.
- **Found for C4-5.** `drake_of()` takes the puzzle's breed as both the target and the mount for the carry limit. A
  puzzle hunting the Ember wyrm while flying the copper drake needs the mount kept apart from the target.
- **Tests.** `tests/test_plume.py` (7: emissivity zero off the bands and one when thick, hotter gas has wider bands, off
  changes nothing, the Middle Glow more than doubles and the Far Glow moves under 1 %, the air takes the centre and the
  wings arrive and thin with range, the attribution reproduces the plume and calls it the source, the breed loads).
  pytest 872 passed, 5 skipped; Playwright 76/76.

**Deviations.**
- **W74. The glowing-gas model (E3).** Illustrative band shapes, not line-by-line or measured gas emission; the widths
  are chosen so the wings survive the 5 cm⁻¹ band model's air, which is itself the limit on how well the loss of the
  band centre is shown. It adds keys to the IRST source, off by default.

### Chapter 4 task C4-5 results: lessons, puzzles and the Fourth Proving (2026-12-21)

Zach said "Go" after reviewing C4-4, and chose "A scout glass where uncooled wins" for the crystal choice.

**What the simulator said about the proposed puzzles.** Two findings reshaped them (my proposal, not the doc's):
- The Middle Glow cup never fills within a frame on the patrol. At Steaming South noon the background pours in
  396,200 electrons a millisecond, so the 10 million cup fills in 25 ms against the 10 ms longest drinking time. Noon
  and 03:00 differ by only 10-20 %. So "don't overflow at noon, don't starve at night" has no window on the patrol
  glass, and 4.2 as proposed could not work. (A smaller cup was tried and rejected: see the next point.)
- The Third Proving has about 1 % of reach to spare (64.6 km against 64.0). Change requests re-run every passed Proving
  with the whole ledger, so any Chapter 4 lock that costs the patrol reach (a shorter drinking time, a smaller cup, a
  faster frame, a warmer crystal) reopens Chapter 3, and often nothing can recover it. So Chapter 4 locks only what
  keeps the earlier Provings: crystal warmth (85 K) and how the crystal is read (while drinking).

**The chapter** (`data/campaign/ch4.yaml`; lessons by the Alchemist, the Clockwright and the Old Rider):
- **4.1 The Crystal Cup** (estimate, no lock): from the crystal's data sheet (cup, longest drinking time, and the noon
  charge from the simulator), how long the noon sky takes to fill the cup (25.2 ms); predict whether it fills within
  10 ms (no). The misconception note says a Far Glow crystal's cup fills in under a millisecond at the same noon.
  New equation card "How long the cup takes to fill" (`formulas.fill_time_ms`).
- **4.2 The Frost Engine** (choose, no lock; Zach's choice): a light near-watch glass (50 mm, 100 mm, F/2) for Old Rider
  Hask's scout drake. The cooled crystal reaches 52.3 km in the Steaming South but weighs 4.12 kg against the scout's
  3.5 kg; the uncooled warming lattice reaches 22.9 km at 2.92 kg. The requirement is 22.8 km, so uncooled is right.
  The patrol glass stays cooled.
- **4.3 Cold Enough** (optimize, locks crystal warmth): the warmest crystal that keeps the patrol's reach at noon, 03:00
  and dusk. Dark charge fills the cup: 77-90 K costs a few hundredths of a km, 101 K costs 3.5 km, 113 K halves the
  reach. Taken at 85 K (64.6 km), because at 88 K the Second Proving's old F/12 glass falls short (30.999 against
  31.0 km): its grains see so little sky that dark charge counts sooner. Reference 85 K, must-fail 89 K.
- **4.4 How Should It Be Read?** (choose, locks the readout mode): at 100 frames a second a full frame takes 8.2 ms to
  read. Integrate-then-read leaves 1.8 ms and 52.7 km; integrate-while-read keeps 10 ms and 64.5 km. Requirement
  58.4 km.
- **4.5 The Ember Wyrm** (choose glow-colour, no lock): the breathing Ember wyrm, hunted from the copper drake. Middle
  Glow beyond 90 km, Far Glow 47.8 km; requirement 65.6 km.
- **The Fourth Proving**: Frostmarch noon and 03:00, Steaming South noon, 03:00 and dusk, and the breathing Ember wyrm;
  reach 64 km (reference 64.5 km); no cup may overflow (background fill at most 1, a fixed second requirement); the
  copper drake carries 5.42 kg with the long patrol's fuel. Depends on 2.1, 2.3, 3.2, 3.3, 4.3, 4.4.
- **The long patrols begin** (`cr-long-patrol`): fires on 4.2's lock, four-hour patrols, reopens 3.2's lens width. The
  reference glass fits (5.42 of 6 kg); a heavier lens may not, and then the lens is reopened.
- **Thrift stars** on 4.3, 4.4 and the Proving against a Chapter 4 budget (6 kg, 60 W, 1,000 silver), cut-offs
  [1.0, 0.95, 0.91] so the reference design with its fuel (0.90 of the weight budget) earns three.

**Game-layer additions (no engine change).**
- `mount:<id>` in a puzzle's `use`: the drake that carries the glass when it is not the one hunted (4.2's scout, 4.5's
  Ember wyrm). It sets the carry limit only; a mount may be a carry limit in `economy.yaml` without being a breed.
- A `crystal` preset family (`data/crystals.yaml`): `cooled` is exactly the MWIR preset; `uncooled` is a Far Glow
  warming lattice with the engine's default 50 mK NETD.
- Spec sheets may show an engine number (`output: background_e_per_ms`, checked against the simulator by a test) and
  take a title. Integration time (`float_or_choice`) can be unlocked as a number.
- `solve` treats extra requirements as fixed values: a design that breaks one is blocked like one over the carry limit,
  and the split rule leaves out blocked choices (4.2).
- Web: labels for the crystal and readout choices, the sheet's title, the carry line names the mount. No new screens:
  Chapter 4 plays on the existing ones with placeholders (C4-6 checks it in the browser).

**Tests.** `tests/wyrmsight/test_ch4_claims.py` (8: every stated number against the simulator, the scout's carry,
85 K against 88 K on the earlier Provings, the readout times, the mount, the Proving with fuel and no overflow, the
crystal presets); content-rule tests for mounts, sheet rows and fixed requirements; older tests updated for five
chapters, the new request and the reference path. pytest 895 passed, 5 skipped; Playwright 76/76.

**Deviations.**
- **W75. Chapter 4's puzzles differ from the proposal.** The noon-overflow window (proposed 4.2) can't happen on the
  Middle Glow patrol, and Chapter 3's 1 % reach margin rules out Chapter 4 locks that cost reach, so the cup and the
  breath are taught without a lock, the crystal kind on a scout glass (Zach's choice), and crystal warmth and the
  readout mode are the locks. The doc's Proving rule "without overflowing the well at noon or starving at night" is
  kept as the Fourth Proving's fixed no-overflow requirement plus its noon, 03:00 and dusk steps.
- **W76. Game rules added for Chapter 4.** The scout drake's 3.5 kg carry limit and Chapter 4's budget and thrift
  cut-offs are invented, labelled in `economy.yaml` and the puzzle comments.

### Chapter 4 task C4-6 results: Chapter 4 in the browser (2026-12-21)

Zach said "Go" after reviewing C4-5.

- **Walk.** Every Chapter 4 screen (five lessons, five puzzles, the long-patrol letter, the Fourth Proving, the chapter
  end) at 1440 px dark and 390 px light, played through the real UI with a save locked to the end of Chapter 3
  (script `wyrmsight/ch4-walk/walk4.cjs` in project files). It played end to end with no horizontal overflow.
- **Fixed from the walk.**
  - The spec sheet showed 1.000e7 and 3.962e5; whole numbers now read in full (10 000 000, 396 200), as the equation
    card writes them.
  - Places: the lessons sit at "The Alchemist's crystal-works" (the Aerie's map strip, as the Lensgrinder's workshop
    did before its painting); 4.1 and the patrol puzzles at the Steaming South; the scout glass at the Aerie; the
    Fourth Proving and the chapter end in both skies. Chapter 4 is on the world map's three places.
  - Backdrops: no Chapter 4 art is approved, so the patrol puzzles and the Ember wyrm reuse the high patrol (B5) and the
    Fourth Proving both skies, with the copper drake flying as in Chapters 2 and 3; the lessons, 4.1 and the scout glass
    show the map strip.
  - The long-patrol letter showed a Frostmarch-to-Steaming-South reach comparison that had nothing to do with fuel. A
    pass report for a request that adds no steps to a Proving now has no step to explain, so it shows only the letter
    and its pass line.
- **Placeholders still standing (art list above):** the C4 title card, the crystal-works backdrop, the Ember wyrm (the
  4.5 and Proving screens show the copper drake), the frost engine prop and the chapter-end painting.
- **Note.** Locking a Chapter 4 puzzle re-runs three economy-era Provings with their night steps; a lock can take
  20-40 s cold on this container. The new e2e test waits up to 90 s.
- **Tests.** e2e "Chapter 4: ..." plays the chapter through the UI (sheet numbers, the scout's carry limit, the
  long-patrol pass, the fuel in the ledger, guild labels, thrift stars 9 of 9, the end map, axe on five screens).
  pytest 895 passed, 5 skipped; Playwright 77/77.

### Chapter 2 end painting (art E2, 2026-12-22)

Zach picked the second of two candidates. It heads the Chapter 2 end card in place of the map strip (`EndPainting` in
`Backdrop.tsx`, WebP in `web/public/wyrmsight/art/end/`). Desktop crops only the foot of the painting, phones only its
left, so the drake and rider stay whole. Chapters 3 and 4 keep the map strip until their paintings exist.

### Chapter 3 end painting (art E3, 2026-12-22)

Zach's painting, a rider and copper drake flying past a fortress city, heads the Chapter 3 end card the same way
(`darkglass-end`). The drake spans the painting's full width, so phones show all of it at 7:3 instead of cropping to 16:9;
desktop crops only the foot. Chapter 4 keeps the map strip.

### The Alchemist's crystal-works backdrop (art B8, 2026-12-22)

Zach's chosen painting stands over the five Chapter 4 lessons in place of the Aerie's map strip, with the place chip "The
Alchemist's crystal-works" and no drake, since it is indoors (WebP 1680/840 wide, 7:3, in
`web/public/wyrmsight/art/backdrop/`). Desktop crops keep the crystals and the copper still; phones shift right so the
still stays whole. 4.1 (the Steaming South) and the scout glass (the Aerie's near sky) are set elsewhere and keep the map
strip. Still placeholders in Chapter 4: the title card, the Ember wyrm, the frost engine prop and the end painting.

### The background a point source hides (2026-12-24)

Zach asked to fix the gap that the textbook check found: the IRST page counted all the light a source sends and never took
away the light of the background it covers. Published point-target signals are the contrast, `A (L_target − L_background)`
through the path. `irst.py`, `irst_attribution.py` and the synthetic look now use it (THEORY.md, "IRST page: point-source
chain", steps 1, 2 and 5; `docs/IRST_EXAMPLE.md` recomputes it by hand). The imager page always did this and is unchanged.

- **W77. The point-source model changed for every IRST result.** Three things go together. The source hides the background
  beyond it (a plume hides only what its gas absorbs). A grey source reflects the sky and sun it does not emit, as the
  imager's target does; without that, a source like its surroundings would look dark. A source may now be darker than its
  background, so both signs are tested and each gets half of the false alarms (threshold `Q⁻¹(Pfa / 2)`, as on the imager
  page). Limits kept: the reflected light uses level-ground illumination at any height, and an amber notice says so.
- **W78. A drake on the wing is 320 K on the IRST page (was 305 K).** With the background counted, a 305 K drake over the
  Steaming South's 310 K afternoon ground is nearly invisible: from the 6 km patrol it is never sighted at 13 km or beyond,
  where the sweep starts, so Chapters 2 to 4 could not be played by day. Its scales now warm from 305 K at rest (Prologue and Chapter 1, unchanged) to 320 K in flight;
  2.1's lesson and the codex say so. This is a game assumption, set in one place (`breeds.yaml`), and a story choice Zach
  can reverse; at 305 K the patrol chapters would need a redesign around night flying.
- **W79. A Proving's requirement counts the steps a change request has already added.** The Third Proving is judged with the
  night raids' steps from the start, and the Steaming South's dusk (64.0 km) is now its hardest. `solve` therefore includes
  them for the reference rule.
- **W80. The scout glass (4.2) flies at 3 km with the Aerie patrol's sweep (3–55 km).** The warming lattice's reach is now
  10.6 km in the Steaming South, below the 13 km at which the Darkglass watch's sweep starts.
- **W81. 2.1's second reason is new (`same-share-of-both`).** The Middle Glow now leads in the Frostmarch too, so "what wins
  in the Frostmarch wins everywhere" stopped being a mistake. Older drafts that hold the old reason predict again.
- **W82. The night raids no longer break any Second Proving that holds by day.** A 320 K drake stands out more over the
  night's cooler ground. The request still fires and still reopens choices when a design fails; the tests use a hazier dusk.

- **W83. The Second Proving keeps 5 % of room (`solve: slack`).** 4.3's reach is now met up to about 90 K,
  but the Second Proving's old F/12 glass fell 1 % short at 90 K: a crystal that passed
  its own puzzle would have broken an earlier Proving. Every design that passes 2.3 still passes the Proving.

Every right answer is the same as before except 4.3, which may run 4 K warmer. Reach requirements at Pd 0.9, re-solved in play order (km):

| Puzzle | Before | Now | Right answer |
|---|---:|---:|---|
| 2.1 The Thirsty Sky | 22.7 | 17.5 | Middle Glow (24.6 against 12.4) |
| 2.3 Climb Above It | 31.3 | 28.8 | 6 km |
| Second Proving | 31.0 | 27.0 | |
| 3.2 Wider Glass | 65.7 | 64.9 | 70 mm |
| 3.3 Wide or Narrow | 64.6 | 64.2 | 200 mm |
| Third Proving | 64.0 | 63.0 | |
| 4.2 The Frost Engine | 22.8 | 10.6 | warming lattice |
| 4.3 Cold Enough | 64.6 | 63.9 | 89 K (was 85 K, which still passes) |
| 4.4 How Should It Be Read? | 58.4 | 58.2 | reading while drinking |
| 4.5 The Ember Wyrm | 65.6 | 55.3 | Middle Glow |
| Fourth Proving | 64.0 | 63.0 | |

2.2's answer (reach in fog over reach in clear air) moves from 0.19 to 0.17.

pytest 904 passed, 5 skipped; Playwright 77/77.

## Wyrmsight side quest: The High Aeries (2026-12-24, Zach: "build the first side quest that makes sense")

**Why this one.** Of the design doc's four, the High Aeries (high fort, long thin paths) builds on Chapter 2 alone and
needs no engine change. The Glass Sea needs a sea background and glint, the Wyrmling flock comes after Chapter 5's search
ideas, and the Near Glow must stay ungraded.

**The unlock (the doc says only "unlocked by chapter").** It opens on the chapter map once the Second Proving is locked,
and Chapter 2's end offers it. It is optional: the main order skips it. A puzzle left mid-way on either side is kept.

**What it teaches.** Thin air gives reach back, and it gives most to the glow-colour that was losing most.

| Puzzle | Task | Set by the simulator |
|---|---|---|
| 1 High Pass, Low Valley | read valley ÷ high-pass reach off the plot | 0.711 (68.6 km ÷ 96.5 km), within 10 % |
| 2 A Glow-Colour for the Heights | choose the glow-colour | ≥ 71.8 km at noon and 03:00: Middle Glow 96.5 and 96.2, Far Glow 53.7 and 64.8 |
| 3 The Watch Floor | lowest drake height that keeps the reach | ≥ 89.0 km in clear air and valley haze: 3,000 m holds, 2,500 m fails |
| Proving: Above the Weather | both choices at noon, 03:00, over haze and fog | ≥ 89 km: 89.0, 90.0, 90.4 |

The fort's glass stands at 10 km in midlatitude-winter air. Raising the drake from 500 m to 4 km adds 27.9 km to the Middle
Glow's reach, most of it through transmission, and 10.0 km to the Far Glow's, which already got most of its glow through
and is held back by its bright background and wider blur.

**How it is built.**
- `data/campaign/sq-high-aeries.yaml`, listed under `side_quests:` in `campaign.yaml`. A side quest is a chapter file
  with `after:` (the Proving that opens it) and a number from 101, which the player never sees. The loader refuses a
  quest that uses ideas not taught by its opener's chapter, or depends on a puzzle outside itself.
- Map section "Side quests", a fourth place on the world map, and `web/src/wyrmsight/sideQuest.ts` for travel between
  the two. Restarting the quest removes only its own decisions.

**Deviations.**
- **SQ1. A side quest flies its own instrument.** The doc's "every locked choice carries forward" holds within the quest
  and within the main campaign, never across. Otherwise the fort's Middle Glow or a skipped quest would change later
  Provings. Ledger entries gain an optional `quest` field; the save format number is unchanged and older saves load.
- **SQ2. No change request, coins or carry limit.** The glass is bolted to a fort and flies on no drake, so Chapter 3's
  economy rules do not apply, and a quest lock re-runs no main Proving.
- **SQ3. The fort looks down.** Level and upward paths lie outside the validated envelope (depression 2.5° to 68.8°), so
  they can't be graded. The drakes fly at 0.5 to 4 km below a 10 km fort.
- **SQ5. Re-solved after W77 and W78 (2026-12-31).** The quest was first frozen before the hidden background was counted and
  the drake warmed to 320 K. With both, the Middle Glow's reach to a drake at 5 km ran past the 100 km sweep, which can't
  go further inside the validated envelope. The high pass is now 4,000 m and the watch floor's limit 4,000 m. The text no
  longer says the Far Glow won the Frostmarch (W81) or that both glow-colours reach the valley equally.
- **SQ4. Game rules, not physics:** the 10 km fort, the 3,000 m design point behind puzzle 3's reach, and the 10 %
  tolerance in puzzle 1.

**Placeholders (art needed).** The world-map strip stands in for a title card, a high-fort backdrop and an end painting.

**Engine changes:** none.

**Tests.** `tests/wyrmsight/test_side_quest.py` (separation from the main design, saves, unlock, loader rules, every stated
number against the simulator, every passing watch floor holds the Proving), `sideQuest.test.ts`, a quest case in
`chapterReset.test.ts`, and two e2e tests (desktop play-through, phone).

## Chapters 5 to 7 as story chapters, and the campaign's end (2026-12-31, Zach: "finish out the game so it's functionally complete")

After the Fourth Proving the game stopped at "The campaign so far is complete". It now goes on through Chapters 5, 6 and 7
as chapters to read, then to an end screen.

- **ST1. Story only.** No puzzle, number, lesson or sensor model. The text is the story draft Zach was given on 2026-12-24.
  The first scene of each says there is nothing to solve and that the design stays as locked. The design doc's puzzles for
  these chapters are not built.
- **ST2. Their own type.** `campaign.yaml` `story_chapters:` lists `campaign/story-ch5.yaml` to `story-ch7.yaml`, read as
  `StoryChapter`, never `Chapter`, so grading, regrading, the trade study and the play order never see them. The loader
  refuses digits and unknown mentors, and numbers that don't carry on from the last playable chapter.
- **ST3. Progress sits beside the save** (`wyrmsight.story.v1`), like the lessons read: a story chapter is not a decision.
  Start over and restarting a main chapter clear it. A save opened in another browser starts the story at Chapter 5.
- **The end screen** lists stars per chapter, the trade study, any side quest still open, and the way to the map.
- **Smaller gaps closed:** a puzzle being fetched says "Opening ..." instead of flashing "targets are still being set"; the
  map's and codex's back buttons name where they lead; the map no longer numbers Chapter 1 as item 2; the Ember wyrm's
  codex page, which existed but never opened, opens after Chapter 4.

Art still missing: the Stormwall backdrop (Chapter 6 shows none), the Sigil-Reader's portrait, Chapter 4 to 7 title cards
and end paintings.

**Tests.** `story.test.ts`, loader rules in `test_content.py`, and an e2e test that plays the whole campaign through its
own buttons from a new player to the end, then the side quest.

pytest 932 passed, 5 skipped; Playwright 80/80.
