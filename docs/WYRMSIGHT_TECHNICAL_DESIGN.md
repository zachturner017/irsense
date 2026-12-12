# Wyrmsight technical design

Dec 12, 2026 · @Zach Turner

## Scope and context

This document describes how Wyrmsight is built on irsense, sized for slice one (Chapters 1–2: six puzzles, two Provings, one change request) and laid out so the remaining chapters add content and engine features without changing the architecture. The game design lives in `WYRMSIGHT_GAME_DESIGN.md`; this document covers modules, data, state, APIs, persistence, tooling, performance and tests.

**Constraints inherited from irsense**

- The Python engine is the only physics implementation; the browser only draws what the server returns.
- Backend: FastAPI (`irsense_server/app.py`). Frontend: React 19, uPlot for plots, KaTeX for equations, built with Vite and committed to `web/dist/`.
- Fully offline: no CDN, web fonts, analytics or remote assets; a Content-Security-Policy that allows only the serving host; binds to 127.0.0.1 by default.
- Single user on one machine today; no accounts, no database.
- Results carry provenance: model version, schema version, SHA-256 of every data file, and a config hash (`provenance.py`).
- Existing server limits stay in force (request size, range counts, IRST calculations two at a time with six waiting).

**Design goals**

1. The game layer never changes physics results; it composes configs and reads results.
2. Every grade is reproducible from a saved game: same ledger, same engine version, same grade.
3. Content is data and is validated by tests; adding a puzzle needs no code change.
4. Existing views (`/`, `/?view=irst`) are untouched; the game is a third view.

**Non-goals for slice one:** accounts, classroom mode, multiplayer, art assets beyond simple portraits, mobile layout, and any of the new physics features listed in the game design doc.

## System overview

```mermaid
flowchart TB
  subgraph Browser
    SAVE[Save game: browser storage, JSON file]
    VIEW[Wyrmsight view: panels, reducer, Lens toggle]
    REUSE[Reused explorer parts: Controls, plots, Explain]
    VIEW --> SAVE
    VIEW --> REUSE
  end
  subgraph Server["FastAPI server (irsense serve)"]
    ROUTER[/api/wyrmsight router: campaign, preview, judge, lock, replay/]
    STREAM[/api/stream existing: live edits for imager-page puzzles/]
  end
  subgraph Game["irsense.wyrmsight: game layer"]
    LOADER[Loader] --- LEDGER[Ledger] --- JUDGE[Judge] --- REQ[Change requests]
  end
  subgraph Engine["irsense engine: physics, unchanged"]
    IRST[irst.evaluate] --- ATTR[irst_attribution NEW] --- VAL[Validity, cache, provenance] --- IMG[engine.evaluate]
  end
  VIEW --> ROUTER
  REUSE --> STREAM
  ROUTER --> Game
  JUDGE --> Engine
  STREAM --> IMG
```

Calls run downward only: the browser talks to the API, the API calls the game layer, and the game layer calls the engine. Imager-page puzzles stream live edits through the existing `/api/stream`. The one new engine module, IRST attribution, is highlighted.

## Module layout

The game is a new `irsense.wyrmsight` package plus a server router and a frontend folder. Nothing in the existing physics modules is edited for slice one.

```
src/irsense/wyrmsight/
  __init__.py
  model.py          # dataclasses: Campaign, Chapter, Puzzle, Proving, ChangeRequest, LedgerEntry, SaveGame
  loader.py         # reads and validates campaign YAML, lexicon and economy; resolves references
  ledger.py         # ledger replay to a config; diff, apply, reopen, export
  judge.py          # evaluates a design for a puzzle or Proving; pass, margin, stars, attribution
  requests.py       # change-request engine: re-run Provings, rank decisions to reopen
  economy.py        # SWaP-C prices and design rules (game layer, never physics)
  lexicon.py        # guild term <-> real term <-> config key
  cli.py            # `irsense wyrmsight check | solve | play-test | export`
  data/
    campaign/       # ch1.yaml, ch2.yaml ... one file per chapter
    lexicon.yaml
    economy.yaml
    breeds.yaml     # target presets as IRST/imager config overrides
    story/          # mentor lines and codex text, markdown
src/irsense_server/
  wyrmsight_api.py  # APIRouter mounted at /api/wyrmsight
web/src/wyrmsight/
  WyrmsightApp.tsx  # view root, selected by ?view=wyrmsight in App.tsx
  state.ts          # game state machine (reducer)
  api.ts            # typed client for /api/wyrmsight
  panels/           # Brief, Predict, Design, Debrief, Ledger, ChangeRequest, Codex
  lexicon.ts        # Lens toggle: label mapping
tests/wyrmsight/
  test_content.py   # schema, references, keys, lexicon
  test_fairness.py  # reference solutions pass, must-fail designs fail
  test_requests.py  # change requests fire and recover
  test_ledger.py    # replay, reopen, save and load round trip
web/e2e/wyrmsight.spec.ts
```

**Dependency rule:** `wyrmsight` imports from the engine (`irst`, `engine`, `attribution`, `sensitivity`, `validity`, `explain`, `provenance`, the config classes); the engine never imports `wyrmsight`. A test enforces this by import inspection, so the engine stays usable without the game.

**Reuse, not fork:** the frontend imports `Controls`, the plot components, `Explain` and the KaTeX helper from `web/src/` as they are. Where a component needs a new behaviour (for example, showing only unlocked keys), it gains an optional prop with today's behaviour as the default.

## Data model

Four kinds of data: campaign content (read-only, shipped), the ledger (the player's design), the save game (ledger plus progress), and engine results (computed, cached, never saved as truth).

**Campaign content** is YAML, one file per chapter, loaded into frozen dataclasses by `loader.py`. The puzzle schema is the one drafted in the game design doc. Two rules are added here:

- **Choices map to coupled preset diffs, never to single keys.** A `choose` option such as "LWIR" applies the app's existing band preset (`bands.BAND_PRESETS`), which changes the detector family with the filter. Setting only the filter edges is a trap: in a check run on 2026-12-12, moving the default IRST config's filter to 8–12 µm without changing the detector gave a peak SNR near zero, because the default detector does not respond there.
- **Every puzzle declares its page** (`irst` or `imager`). The ledger keeps one config per page; a puzzle reads and writes only its page's config, and shared physics settings (band, atmosphere, optics, detector) are copied between pages by an explicit mapping in `ledger.py`, using `irst.to_imager_config` as the reference.

**Ledger entry**

```json
{
  "seq": 7,
  "puzzle": "ch2-p3-climb",
  "page": "irst",
  "diff": {"geometry": {"sensor_altitude_m": 4500.0}},
  "rationale": "Above the haze layer; lowest altitude that meets the reach.",
  "prediction": {"kind": "number", "value": 4000.0, "correct": true},
  "result": {"pass": true, "margin": 1.18, "stars": {"margin": 2, "thrift": 3, "insight": 3}},
  "hints_used": 1,
  "provenance": {"model_version": "…", "schema_version": 0, "config_hash": "…"},
  "supersedes": null,
  "reopened_by": null
}
```

The current design is `defaults ⊕ entries[0..n]`, applied in `seq` order with the same nested merge as `guided.merge`. A reopened decision appends a new entry with `supersedes` pointing at the old one and `reopened_by` naming the change request; old entries are never edited, so the ledger is an audit trail and the trade-study export reads straight from it.

**Save game**

```json
{
  "format": "wyrmsight-save/1",
  "campaign": {"id": "wyrmsight", "version": "0.1.0", "content_hash": "…"},
  "engine": {"model_version": "…", "schema_version": 0, "data_files": {"…": "sha256…"}},
  "player": {"lens": "guild"},
  "position": {"chapter": 2, "puzzle": "ch2-p3-climb", "state": "design"},
  "pending_requests": [],
  "ledger": [ ]
}
```

**Engine results** are never stored as the record of a grade. On load, the judge recomputes the grades it needs; stored results in ledger entries are a cache and a cross-check, compared against recomputation when the engine version changes (see Persistence and versioning).

## Game state machine

```mermaid
stateDiagram-v2
  Brief --> Predict
  Predict --> Design
  Design --> TestFire
  TestFire --> Debrief
  Debrief --> Design: fail, revise
  Debrief --> Lock: pass
  Lock --> ProvingBroken
  state ProvingBroken <<choice>>
  ProvingBroken --> ChangeRequest: yes
  ProvingBroken --> NextPuzzle: no
  ChangeRequest --> Design: reopen 1-2 decisions
  NextPuzzle --> Brief: continue (or chapter Proving)
```

The reducer in `state.ts` implements these states; Provings run the same loop with the whole design under test. A failed test-fire returns to Design; a lock that breaks an earlier Proving opens a change request, which reopens one or two earlier puzzles in Design with their old answers pre-filled.

**Rules the reducer enforces**

- Predict is mandatory before Design unlocks; the prediction is frozen once Design starts.
- Design keeps the last preview result; a reload restores the state and the candidate from the save, not from the preview cache.
- A change request can arrive only on Lock, never mid-design, so the player is never interrupted while editing.
- While a change request is open, the next puzzle stays unavailable until every reopened decision is re-locked or the reference-design fallback is taken.

## Judge and grading

The judge turns a candidate design into a verdict: pass or fail, margin, stars, and the material for the debrief. It is a pure function of (campaign content, ledger, candidate diff, engine version), so the same inputs always give the same grade.

**Steps for one puzzle**

1. Replay the ledger to the current config for the puzzle's page and apply the puzzle's `base`.
2. Reject the candidate if it touches a key outside `unlocked`, or sets a value outside the puzzle's own limits (stricter than the schema's hard limits where the puzzle says so).
3. Apply the economy's design rules (for example, jitter from gimbal grade, wavefront-error floor from f-number) to produce the config the engine sees. The rules are recorded in the verdict, so the player sees what was imposed.
4. For each `step` in the puzzle, apply its overrides and evaluate: `irst.evaluate` or `engine.evaluate` with `headline()`.
5. Validity gate: any amber notice from `validity.check` (imager) or the IRST result's `notices` on a requirement-bearing step fails the puzzle with "outside what the model was built for", so no grade rests on extrapolation.
6. Check every requirement against every step; take the worst case for margin.
7. Price the design in SWaP-C from the economy; compute stars from the thresholds in the puzzle.
8. Build the debrief: the attribution of the change from the previous locked design, the misconception text matched to the player's prediction, and the explainer keys.

**Metrics** (the vocabulary requirements may use)

| Metric | Source | Notes |
| --- | --- | --- |
| `range_pd90_km`, `range_pd50_km` | `headline.r90`, `r50` | Status `within` gives a value; `beyond` is a lower bound and counts only where a lower bound proves the requirement (the rule `guided.check` already uses); `never` fails |
| `range_pd90_cum_km` | IRST `headline.r90_cum` | Cumulative over scans |
| `snr_at_km` | per-range SNR | Interpolated at a stated range |
| `well_fill_max` | imager results | Fraction of full well; requirement-bearing for window puzzles |
| `false_alarms_per_hour` | IRST `far_check_per_hour` |  |
| `revisit_s` | IRST `scan` | Search-timing puzzles |
| `swapc.weight`, `swapc.power`, `swapc.cost` | economy | Game layer, shown with the coin icon |

**Attribution gap.** `attribution.py`, `sensitivity.py` and `validity.py` take the imager `Config` and call the imager engine; the IRST page has none of them, and five of the six slice-one puzzles are on the IRST page. Slice one needs an IRST attribution (the same symmetric one-at-a-time swap over IRST stages: source intensity, transmission, path radiance, blur fraction, sensor and noise, threshold). It belongs in the engine as `irst_attribution.py`, beside the existing module, so it also serves the IRST page outside the game.

**Estimate puzzles** are graded against the engine's own number (for example, in-band radiance from `radiometry.py`) with a tolerance stated in the puzzle; the slate shows the engine's working afterwards.

## Change-request engine

After every lock, `requests.py` checks whether the new design breaks any earlier Proving and, if so, builds a change request that reopens at most two decisions.

**Algorithm**

1. **Fire scripted requests** whose trigger matches the just-locked puzzle or chapter boundary. A scripted request adds steps or tightens requirements on named Provings (for example, adding the tropical atmosphere to every later Proving).
2. **Re-run Provings.** For each passed Proving, judge the current design against it. Results are memoized on (Proving id, config hash, engine version), so a Proving whose inputs did not change is not recomputed.
3. **Collect failures.** If none fail, stop.
4. **Find candidates.** The locked decisions that can affect a failing Proving are those whose keys feed it: the union of each decision's `locks` and the Proving's declared `depends_on`, filtered to decisions locked before the failing check.
5. **Rank candidates** by recoverability: for each candidate, sweep its unlocked keys over their puzzle limits (a short sweep, 5–7 values per key, preview fidelity) and record the best metric reached. Rank by the margin recovered, then by how recently the decision was locked (prefer reopening recent work).
6. **Build the request:** the failing Proving, the attribution of what changed since it last passed, the top one or two candidates, and the mentor dialogue keyed to the stage that dominates the attribution.
7. **Apply:** the reopened puzzles go back to the design state with their previous answer pre-filled. On re-lock, the ledger appends superseding entries and the engine loops back to step 2.

**Termination.** Each request reopens at most two decisions, and a decision can be reopened by the same Proving at most twice. If a Proving still fails after that, the game offers the chapter's reference design for the reopened decisions (with an insight-score cost) instead of looping. A test drives the engine from every reference ledger to confirm that it terminates.

**Cost.** In slice one, a lock re-runs at most two Provings of one or two steps each, which is a handful of IRST evaluations; ranking adds one short sweep per candidate key. The budgets are in Performance budgets.

## API endpoints

A FastAPI `APIRouter` in `irsense_server/wyrmsight_api.py`, mounted at `/api/wyrmsight` by `create_app`. It applies the existing request-size limit, error format (`ApiError`) and IRST concurrency limits. The server is stateless about the player: every call carries the ledger (or the save game), so the browser owns the save and the server never stores one.

| Endpoint | Body | Returns |
| --- | --- | --- |
| `GET /campaign` | — | Chapters, puzzle summaries, lexicon, economy prices, campaign and content hashes |
| `GET /puzzle/{id}` | — | Full puzzle: brief, unlocked controls (schema entries filtered to the unlocked keys, with puzzle limits), steps, prediction form, hint tiers |
| `POST /preview` | `{ledger, puzzle, candidate}` | Engine results for the candidate at preview fidelity, for live plots while the player edits; no grade |
| `POST /judge` | `{ledger, puzzle, candidate, prediction, rationale}` | Verdict: pass, metrics per step, margin, stars, imposed design rules, debrief (attribution, misconception text, explainer keys), the new ledger entry to append |
| `POST /lock` | `{ledger, entry}` | Updated ledger, plus any change requests fired (scripted and design-driven) |
| `POST /replay` | `{save}` | Current configs per page, progress, and a regrade report if the engine version differs from the save's (see Persistence and versioning) |
| `POST /export/trade-study` | `{save}` | Markdown or HTML trade study built from the ledger |
| `GET /codex/{id}` | — | Codex entry text and the engine-computed figures for it |

**Live editing** reuses the existing transport rather than adding a new one: imager puzzles stream through `WS /api/stream` as the explorer does, and IRST puzzles call `POST /preview`, which wraps `irst.evaluate` with the same latest-wins cancellation the frontend client already applies.

**Validation** is shared with the existing API: candidates are merged into a config and parsed by the same config parsers, so a value the explorer would refuse is refused here too, before the puzzle's own stricter limits apply.

## Frontend structure

A third view, selected the way the IRST page is today: `App.tsx` checks `?view=wyrmsight` and renders `WyrmsightApp`. No router library is added.

**Layout (desktop, slice one)**

- **Left rail:** the Design panel, which is the existing `Controls` component given an `allowKeys` prop (the puzzle's unlocked keys) and a `limits` prop (the puzzle's stricter bounds). Locked keys are hidden; a "design so far" disclosure lists them read-only.
- **Centre:** the plots unlocked so far, reusing the existing uPlot components, plus the Brief at the top and the Debrief below once judged.
- **Right drawer:** the existing `Explain` drawer, restyled as the mentor's Real physics panel, and the Codex.
- **Top bar:** chapter and puzzle position, the Lens toggle, the SWaP-C ledger (coin icon), save and load.

**State.** One reducer in `state.ts` holds the save game and the current loop state; panels dispatch events and never call the API directly. Side effects (API calls, autosave) run in a small effect layer keyed on state transitions, which keeps the state machine testable without a browser.

**Lens toggle.** `lexicon.ts` maps each schema key and plot label to its guild term. Components receive labels through one `useLabel(key)` hook, so switching lenses re-renders labels without touching component logic. Units are never translated.

**Plot unlocking.** Each chapter's YAML lists the plots it unlocks (by the explorer's plot ids). The centre column renders only unlocked plots; the first time a plot appears, the debrief introduces it.

**Accessibility** follows the existing app: keyboard-operable controls, text labels on charts, CSV export per plot, and the axe-core checks extended to the new view in light and dark themes.

**Bundle.** No new runtime dependencies: React, uPlot and KaTeX as today. Portraits and breed art (if any) ship as local assets under `web/public/wyrmsight/`, keeping the app offline and inside the current Content-Security-Policy.

## Persistence and versioning

**Where saves live.** The browser owns the save game; the server stores nothing about the player.

- **Autosave** to browser storage after every lock, wrapped in try/catch, since storage can be unavailable or cleared.
- **Save file:** download and upload of the save as JSON (`.wyrmsight.json`), the durable copy and the way to move between machines.
- **Share link:** the ledger as a compressed diff in the URL, like the explorer's share link, for showing a design to someone else (not for full progress).

A server-side store is deferred until a classroom mode needs one (see Open questions).

**Three versions matter**

| Version | Where it comes from | What a mismatch means |
| --- | --- | --- |
| Save format (`wyrmsight-save/1`) | The save file | Older formats are migrated by `ledger.py` on load; newer ones are refused with a clear message |
| Campaign content (version and content hash) | `GET /campaign` | A puzzle the save references may have changed: re-judge it; if it no longer exists, the save resumes at the chapter start with the ledger kept |
| Engine (model version, schema version, data-file hashes) | `provenance.py`, recorded in each ledger entry | Physics may have changed: regrade (below) |

**Regrade on engine change.** `POST /replay` recomputes every ledger entry's verdict when the save's engine provenance differs from the running engine. The report lists entries whose pass or stars changed. Rules:

1. A pass never becomes a fail silently: if a past puzzle now fails, the save is flagged and that chapter's Proving is re-run as a change request ("the guild's measurements have improved").
2. Stars may go up or down; the report shows both values.
3. Within one engine version, grades are bit-for-bit reproducible, because the engine is deterministic and the ensemble seed is fixed.

**Content and engine pinning in CI.** Campaign content records the engine version its reference solutions were generated against; CI regenerates them and fails if any reference solution's verdict changes, so an engine change that breaks a puzzle is caught before release, not by a player.

## Content pipeline and tooling

Puzzles are authored as YAML and markdown and never contain a number the engine has not produced. The CLI is how an author turns an idea into a fair puzzle.

**CLI** (`irsense wyrmsight …`, added to the existing `irsense` entry point)

| Command | Does |
| --- | --- |
| `check` | Loads all content; validates schema, references, unlocked keys, lexicon keys, explainer keys and plot ids; reports every error with file and line |
| `solve <puzzle>` | Sweeps the unlocked keys over the puzzle limits from the reference ledger and prints the region that passes, the best design and the margin; used to set requirement values and star thresholds |
| `freeze <puzzle>` | Writes the reference solution, must-fail designs and requirement values from `solve` back into the YAML, with the engine version they came from |
| `play-test <chapter>` | Plays a chapter headless from a reference ledger with scripted answers; prints verdicts, change requests fired and timings |
| `export <save>` | Builds the trade study from a save file |

**Authoring workflow**

1. Write the puzzle's brief, unlocked keys, steps and requirement metric with placeholder values.
2. Run `solve` to see where the pass region lies; choose a requirement that leaves a real decision (neither everything nor almost nothing passes).
3. Run `freeze`, then `check`.
4. Write the debrief and misconception text against the solved behaviour; any claim of direction goes into the puzzle's `claims` list and is checked by the test suite like the guided scenarios.
5. `play-test` the chapter, then commit.

**Breeds and lexicon** follow the same rule: breed presets are config overrides validated by `check`, and every lexicon entry names a schema key or is marked `concept`.

**Story text** lives in markdown under `data/story/`, referenced by id from the YAML, so writers can edit prose without touching puzzle mechanics.

## Performance budgets

The prediction-reveal moment needs the verdict within about two seconds. The IRST engine is fast enough once its caches are warm; the first evaluation after start-up is the one to hide.

**Measured** on 2026-12-12 in a two-core cloud workspace, default IRST config, 36 ranges, `irst.evaluate` called directly:

| Evaluation | Time |
| --- | --- |
| First call after start-up (cold caches) | 2.6 s |
| Repeat of the same config | 0.16 s |
| After an optics edit (aperture) | 0.15 s |
| After a band edit | 0.53 s |
| After an atmosphere edit (humidity) | 0.71 s |
| After a sensor altitude edit | 0.68 s |

**Budgets** (on similar hardware; the latency tests enforce them with the existing 2× margin)

| Operation | Budget | How |
| --- | --- | --- |
| `POST /preview` while dragging | 1 s | Preview fidelity; latest-wins cancellation |
| `POST /judge`, two steps | 2 s | Steps evaluated in parallel within the IRST concurrency limit of two |
| `POST /lock` with Provings re-run, no request fired | 2 s | Memoized Proving results; usually zero or one recomputation |
| Change-request ranking | 10 s, in the background | Runs as a sweep job with progress, like the existing sensitivity jobs; the request card appears when it finishes |
| First puzzle of a session | Hidden | Warm the engine at view load with the current chapter's Proving configs |

The judge reuses the engine's staged caches (`cache.py`), so steps that differ only in time of day or altitude share the expensive stages where the cache allows. Slice one adds Wyrmsight cases to `tests/test_latency.py` rather than a separate harness.

## Test strategy

The repository's rule carries over: text cannot drift from what the model does. Tests run in the existing `pytest` and Playwright suites.

| Suite | Checks | Runs |
| --- | --- | --- |
| `test_content.py` | Every YAML file loads; every reference resolves; every unlocked key, lexicon key, explainer key and plot id exists in the schemas | Every commit |
| `test_fairness.py` | Every puzzle's reference solution passes from the reference ledger of the chapters before it; every must-fail design fails; no requirement-bearing step trips the validity envelope; every story claim holds | Every commit |
| `test_requests.py` | Every scripted change request fires where expected; from every reference ledger, recovery is possible within the two-reopen limit; the engine terminates | Every commit |
| `test_ledger.py` | Replay equals the merged config; reopen appends and supersedes correctly; save, load and migrate round-trip; share-link encode and decode round-trip | Every commit |
| `test_judge.py` | Determinism (same inputs, same verdict, run twice); `beyond` and `never` statuses handled as specified; out-of-bounds and locked-key candidates rejected | Every commit |
| `test_layering.py` | No engine module imports `irsense.wyrmsight` | Every commit |
| `test_latency.py` (extended) | Preview, judge and lock budgets | Every commit, with the existing margin |
| `test_regrade.py` | Reference solutions regenerated against the current engine; any verdict change fails with a list of affected puzzles | Every commit; this is the guard against engine changes breaking content |
| `web/e2e/wyrmsight.spec.ts` | Play Chapter 1 and Chapter 2 end to end against `irsense serve`, including the change request; save, reload, resume; Lens toggle; axe-core checks in light and dark | Every commit, network to other hosts blocked as today |

**Unit tests for the state machine** run in Node against the reducer alone (no browser), covering every transition in the state diagram, including a change request arriving during design and a reload mid-puzzle.

## Deployment and packaging

Wyrmsight ships inside the irsense package for slice one and runs wherever `irsense serve` runs today, including air-gapped machines.

- **Package:** `irsense.wyrmsight` and its `data/` are included as package data; the non-editable install copies them along with the configs and built frontend, as `setup.py` already does for the example configs.
- **Frontend:** built into the same `web/dist/` and committed, so running the game still needs no Node.js.
- **Offline:** no new network access at run time; the only network step remains the `pip install` (or the wheel download for air-gapped installs described in the README).
- **Dependencies:** none added on the Python side; YAML loading uses the existing `pyyaml`.
- **Entry point:** `irsense serve`, then `http://127.0.0.1:8000/?view=wyrmsight`. A `--view wyrmsight` flag that opens the browser on the game is optional.
- **Optional extra:** if story text and art grow large, they move to an `irsense[wyrmsight]` extra or a separate `irsense-wyrmsight` package that depends on `irsense`; the layering test keeps that split cheap.

**Release checklist:** `irsense wyrmsight check` clean; full pytest and e2e suites green; `web/dist/` rebuilt and committed; content hash and engine version recorded in the campaign file; export-compliance review of any new chapter before it is pushed to the public repository.

## Slice-one work breakdown

Ten tasks in dependency order. Sizes are rough (S about a day, M a few days, L about a week) and are for sequencing, not commitment.

| # | Task | Depends on | Size | Done when |
| --- | --- | --- | --- | --- |
| 1 | Data model and loader (`model.py`, `loader.py`), `irsense wyrmsight check` | — | M | Chapter 1–2 YAML with placeholders loads and validates |
| 2 | Ledger (`ledger.py`): replay, reopen, save format, share-link encoding | 1 | M | `test_ledger.py` green |
| 3 | IRST attribution in the engine (`irst_attribution.py`) | — | M | Symmetric swap over IRST stages; unit tests at limits; usable from the IRST page too |
| 4 | Judge (`judge.py`) with metrics, validity gate, stars | 1, 2, 3 | L | `test_judge.py` green; verdicts deterministic |
| 5 | `solve` and `freeze` CLI; author the six puzzles and two Provings with engine-set values | 4 | L | `test_fairness.py` green for all six |
| 6 | Change-request engine (`requests.py`) and the redeploy request | 4, 5 | M | `test_requests.py` green; recovery from every reference ledger |
| 7 | API router (`wyrmsight_api.py`) | 4, 6 | M | Endpoints live; API tests cover each |
| 8 | Frontend: view, reducer, panels, `Controls` `allowKeys` prop, Lens toggle | 7 | L | Chapter 1 playable in the browser |
| 9 | Persistence: autosave, save file, replay and regrade | 2, 7, 8 | M | Reload resumes mid-puzzle; regrade report on a forced engine-version change |
| 10 | End-to-end and latency tests; story text pass; three-person playtest | 8, 9 | M | `wyrmsight.spec.ts` green; budgets met; playtest notes recorded |

**Critical path:** 1 → 2 → 4 → 5 → 6 → 7 → 8 → 10. Task 3 (engine work) runs in parallel with 1 and 2 and must land before the judge.

**Good first prompt for an agent:** tasks 1 and 2 together. They touch no existing code, have no engine dependency, and produce the data structures everything else builds on.

## Open questions

- **Repository:** inside irsense (as designed for slice one) or a separate `irsense-wyrmsight` package from the start?
- **Classroom mode:** if instructors need to see players' ledgers and predictions, saves move server-side and the server needs accounts and storage. Decide before Chapter 3 content is written, since it changes persistence.
- **IRST attribution ownership:** add it to the engine as a general feature (as proposed), or keep a game-only version first and promote later?
- **Imager versus IRST share:** slice one is mostly IRST. Does any later chapter need the imager page beyond the roosting-drake puzzle (for example, a target-identification chapter)? If not, the two-page ledger can be simplified.
- **Mobile:** the explorer is desktop-first. Is a phone layout a goal for the game, or desktop only?
- **Telemetry for playtests:** the app is offline with no analytics by design. Playtest data would come from exported save files (predictions, hints, time per puzzle) rather than tracking. Is that enough?
