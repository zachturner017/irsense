# Wyrmsight: game design doc

Dec 12, 2026 · @Zach Turner

## At a glance

Wyrmsight is a seven-chapter puzzle campaign of about 33 puzzles and roughly 7 hours of play, in which the player designs one infrared search-and-track sensor from a blank sheet to a verified instrument. Puzzle counts and times below are estimates to be set in playtesting.

| Chapter | Story beat | Design area | Puzzles | Est. time |
| --- | --- | --- | --- | --- |
| 1. The Heat of Wyrms | Dragons glow in a light no eye sees | Target heat, band choice | 3 | 35 min |
| 2. The Thirsty Sky | The instrument goes blind near the jungle coast | Atmosphere, patrol altitude | 3 | 35 min |
| 3. Darkglass | The first germanium lens is ground | Optics | 6 | 65 min |
| 4. The Alchemist's Crystal | The crystal is grown; the Ember wyrm appears | Detector, cooling | 6 | 75 min |
| 5. The Shivering Saddle | Wingbeats blur the image | Jitter, stabilization, scan | 5 | 60 min |
| 6. False Wyrms | Every cloud edge looks like a dragon | Detection, false alarms, clutter | 6 | 65 min |
| 7. The Dusk Patrol | Verification flight with Old Rider Hask | Uncertainty, margin, model limits | 4 | 50 min |
| **Main campaign** |  |  | **33** | **about 7 h (5–9 h)** |

Each chapter time includes its Proving (about 10 minutes) and any change requests that fire in it (about 8 minutes each); the total adds about 30 minutes of story and codex reading.

**Beyond the main campaign**

- Side quests: 4 (Glass Sea, High Aeries, Wyrmling flock, Near Glow), 3–4 puzzles each, about 2 hours in all.
- Completionist (three stars on every puzzle, full codex): about 12–15 hours.
- Slice one prototype (Chapters 1–2, one change request): about 1 hour.

**Pacing:** one chapter per 45–60 minute sitting; Chapters 3, 4 and 6 may take two. A typical puzzle runs about 8 minutes: 1 to read the brief, 1 to predict, 3–4 to design, 2–3 for the debrief.

**Cast:** Wing Marshal Kade (customer), Quartermaster Tollock (budget), Weather-Scholar Venn (atmosphere), Lensgrinder Harrow (optics), Alchemist Quane (detectors), Clockwright Gear (stabilization), Sigil-Reader Ash (detection and false alarms), Old Rider Hask (flight partner).

## Vision and design pillars

Wyrmsight is a puzzle campaign built on the irsense engine. The player leads a guild of engineers building heat-sight instruments for dragon riders. Each puzzle is one real design decision, and seven chapters carry the instrument from a blank sheet to a complete, physically accurate infrared search-and-track sensor.

The player learns infrared systems design the way a program teaches it: requirements arrive, decisions lock, later findings force earlier decisions open again, and the final design must survive verification against uncertainty.

**Pillars**

1. **The physics is never faked.** Every number comes from the irsense engine. Fantasy changes names, never results. If an effect is not in the engine, the game does not show it until the engine models it.
2. **One decision at a time.** Each puzzle unlocks one to three controls. Everything else is locked to the design the player has built so far.
3. **Predict before you see.** The player commits to an answer or an estimate before the engine reveals the result. Being wrong is the lesson, and the debrief explains why.
4. **Designs mature, and decisions come back.** Later chapters break earlier choices through change requests, so the player learns how subsystems couple.
5. **Many right answers.** Puzzles accept any design that meets the requirement. Scoring rewards margin, budget and insight, so each player ends with their own instrument.
6. **Every claim is tested.** Each puzzle ships with a reference solution that passes and a wrong answer that fails, checked in CI, the same way `tests/test_scenarios.py` checks the guided scenarios today.

**Audience:** engineers new to infrared, students, and program staff (systems, test, management) who need intuition for why a sensor is built the way it is. Players need high-school algebra; the equations are always available but never required to progress.

## World and narrative premise

The kingdom of the Aerie defends its skies with dragon riders. Wild and rival dragons strike from cloud banks, at dusk and in storms, and riders see them only when it is already too late. The Wing Marshal commissions the Brass Guild of Artificers to build a **wyrmsight**: an instrument that sees the heat of a dragon at distances and in weather where eyes fail.

The player is the guild's new **Master Artificer**, the lead engineer. The guild has the craft (lenses, crystals, clockwork, steam) but no one has built a heat-seeing instrument before. Each chapter is a commission milestone, reviewed by the Wing Marshal at a **Proving** (the design review).

**Tone:** steampunk meets high fantasy. Brass, riveted housings, Stirling engines, alchemical crystals, sky-cities and aeries carved into mountains. Wonder at discovery, never parody. The guild treats physics as craft knowledge that is earned, tested and written down.

**The setting teaches the physics:**

- **The Steaming South** (tropical jungle coast): warm, wet air that drinks long-wave heat.
- **The Frostmarch** (subarctic highlands): cold, dry, clear air and cold dragons against cold sky.
- **The Stormwall** (a permanent cloud front): cloud clutter, rain and false alarms.
- **The Glass Sea** (an ocean): sea background, sun glint and horizon paths.
- **The High Aeries** (mountain fortresses): high-altitude sensors and long, thin-air paths.

**Arc:** the commission starts with a single question ("can heat be seen at all?") and ends with a fielded wyrmsight flying a dusk patrol over the Stormwall. The climax is not a battle but a verification flight: the instrument must meet its requirement across the weather it will actually face.

## Cast: mentors and customer

Each mentor owns one subsystem and delivers that subsystem's explanations. A mentor's in-character line always comes with a **Real physics** panel underneath: the equation, the config keys and the engine functions, taken from `explain.py`. Names are placeholders.

| Character | Role in the guild | Subsystem taught | irsense area |
| --- | --- | --- | --- |
| Wing Marshal Ysolde Kade | The customer: commands the Aerie's riders | Requirements, change requests, the Provings | Requirement checks on `headline()` results |
| Quartermaster Bram Tollock | Keeps the guild's ledger and the dragon's carry limit | SWaP-C budget, margin | Game-layer cost model (not physics) |
| Weather-Scholar Isaura Venn | Reads the sky from the guild's tower | Atmosphere: absorption, path radiance, fog, rain, cloud | `atmosphere.py`, `propagation.py` |
| Lensgrinder Odo Harrow | Grinds darkglass optics | Aperture, focal length, f-number, MTF, diffraction | `optics.py` |
| Alchemist Mirelle Quane | Grows the heat-drinking crystals | Detectors: photon vs thermal, quantum efficiency, well depth, dark current, cooling | `detector.py` |
| Clockwright Tamsin Gear | Builds gimbals and gyros | Jitter, smear, stabilization, scan timing | Jitter and LOS-rate keys, `irst.scan_timing` |
| Sigil-Reader Corvin Ash | Reads the instrument's marks and decides what is a dragon | Noise, threshold, false alarms, M-of-N confirmation, clutter | `irst.threshold_sigma`, `pd_confirmed`, `clutter.py` |
| Old Rider Hask | A veteran rider and the player's flight partner | Mission context and the field view: what riders actually need | Scenario framing; plays the uncertainty ensemble in Chapter 7 |

**Voice rules.** Mentors speak in craft language and short sentences. They disagree with each other where real subsystems pull against each other: the Lensgrinder wants a bigger aperture, the Quartermaster wants less brass, the Clockwright warns that a longer focal length magnifies every wingbeat. Those arguments are how trade-offs are introduced.

## Lexicon: fantasy terms mapped to physics

The lexicon is the only place fantasy touches the engine. Every in-world term maps to one real concept and, where one exists, one config key. A **Lens toggle** in the top bar swaps every label between guild names and real names; real units show in both modes. The lexicon ships as data (`wyrmsight/lexicon.yaml`) and a test checks every key against the control schema, as `tests/test_explain.py` does for the explainers.

| Guild term | Real concept | Config key (IRST page) |
| --- | --- | --- |
| Wyrmsight | Infrared search-and-track sensor | the whole `IrstConfig` |
| Heat-light | Thermal infrared radiance | (concept) |
| Glow-colour, the Near / Middle / Far Glow | Spectral band: SWIR / MWIR / LWIR | `band.lambda_min_um`, `band.lambda_max_um` |
| Darkglass | Germanium and other IR optical materials: opaque to the eye, clear in IR | `optics.transmission` |
| Eye of the lens | Aperture diameter | `optics.aperture_diameter_m` |
| Reach of the lens | Focal length | `optics.focal_length_m` |
| Grinding true | Wavefront error | `optics.wfe_rms_waves_at_band_center` |
| The lens's own warmth | Optics self-emission | `optics.emissivity_total`, `optics.optics_temp_k` |
| Heat-drinking crystal | Photon detector (InSb, HgCdTe: "mercury-cadmium-tellurium") | `detector.kind = photon` |
| Warming lattice | Microbolometer (thermal detector) | `detector.kind = thermal` |
| Crystal grain | Pixel pitch | `detector.pitch_um` |
| Crystal cup | Well capacity | detector well-depth key |
| Drinking time | Integration time | `detector.integration_time_ms` |
| Frost engine | Stirling cryocooler (real, invented in 1816) | cooled-detector preset; SWaP-C cost |
| Frost hood | Cold shield | `optics.cold_shield_efficiency` |
| Wingbeat shiver | Line-of-sight jitter | `optics.jitter_urad_rms` |
| Drift | Line-of-sight rate (smear) | `optics.los_rate_urad_s`, `scan.smear_limit_px` |
| Gyre gimbal | Stabilization (reduces jitter, costs SWaP-C) | jitter value chosen through the game layer |
| Sky-sweep | Search pattern: staring, step-stare, panoramic | `scan.mode`, `scan.for_az_deg`, `scan.scan_rate_deg_s` |
| Sky-drink | Atmospheric transmittance | engine output |
| Sky-glow | Path radiance | engine output |
| False wyrm | False alarm | `detection.false_alarms_per_hour` |
| Second sighting | M-of-N confirmation | `detection.confirm_m`, `detection.confirm_n` |
| Stacking glances | Frame integration | `detection.frames_integrated` |
| Cloud-ghosts | Cloud and sea clutter | `clutter.*`, `background.*` |
| The dragon's heat-mark | Target radiant intensity | `source.temperature_k`, `source.emissivity`, source area |
| Scale-sheen | Target emissivity | `source.emissivity` |
| Flicker | Target intensity fluctuation | `source.fluctuation`, `source.fluct_sigma` |
| The crossing hour | Thermal crossover | `site.local_hour` |
| Sighting reach | Detection range at a given Pd | `headline()` output |

**Rule:** no term may mean a thing the engine cannot compute. Magic that would break physics (seeing through cloud, unlimited range) does not exist in this world. Anything that looks like magic must turn out to be a real band, material or algorithm.

## Dragon breeds as target signature classes

Each breed is a target preset that isolates one family of signature physics. Values below are game assumptions to tune in playtesting, not measurements; the game says so in the breed's codex entry. Breeds marked *needs engine work* depend on features listed under New physics needed.

| Breed | Signature physics it teaches | Starting parameters (illustrative) | Where it appears |
| --- | --- | --- | --- |
| Copper drake (common, warm-blooded) | Grey-body emission, Planck curve, contrast against sky | Skin 305 K, emissivity 0.9, 6 m² nose-on, 40 m² broadside | Chapters 1–3, the baseline target |
| Ember wyrm (fire-breather) | Hot-gas emission at 4.3 µm (CO₂) and 2.7 µm (H₂O), and the atmosphere absorbing the line centre | Body as copper drake plus a breath plume at 900–1,200 K, only while breathing | Chapter 4 onward; *needs engine work* (spectral plume) |
| Frost wyrm | Low contrast against cold sky, LWIR versus MWIR, thermal crossover | Skin within 5–15 K of ambient air | Frostmarch chapters |
| Storm drake | Clutter-limited detection: cloud edges, false alarms, M-of-N | Copper drake signature, always flown in front of the Stormwall cloud bank | Chapter 6 |
| Shadow wyrm | Low-emissivity surfaces, reflected sky and sun | Emissivity 0.3–0.5 scales | Late-game challenge, Chapter 7 |
| Sea serpent (surfacing) | Sea background, sun glint, horizon paths | Warm head and neck above a 288 K sea | Glass Sea side quest |
| Wyrmling flock | Small targets, sub-pixel detection, ensquared energy | 1–2 m², several at once | Optional puzzle set |

**Aspect matters.** A dragon seen nose-on is a small target; seen broadside with wings spread it is many times larger. Puzzles state the aspect, and later puzzles require the worst case (nose-on, wings folded in a dive).

**Flicker.** Wingbeats change the visible area through a stroke. This maps onto the engine's lognormal intensity fluctuation (`source.fluctuation`), and it is the reason M-of-N confirmation exists in Chapter 6.

**Codex.** Each breed has a codex page that unlocks on first detection: its spectrum compared with a blackbody at the same temperature, which band sees it best, and why.

## Core loop and puzzle types

Every puzzle runs the same six-step loop. The loop is what teaches; the story only gives it a reason.

1. **Brief.** The Wing Marshal or a mentor states the need in story terms, then the requirement in real terms (for example, "Pd 0.9 at 25 km against a copper drake, nose-on, at dusk").
2. **Predict.** The player commits before touching anything: a choice, a direction ("range goes up or down?") or a number estimated on the guild's slate (a scratch-pad with a calculator).
3. **Design.** One to three controls unlock. Plots relevant to the puzzle are shown; others stay hidden until their chapter.
4. **Test-fire.** The engine evaluates the design live (the existing WebSocket stream: preview, then full fidelity).
5. **Debrief.** The mentor explains the result in character; the Real physics panel shows the equation and the attribution breakdown (`attribution.py`) of what moved the range. A wrong prediction gets a specific explanation of the misconception behind it.
6. **Lock.** The decision is written into the design ledger with the player's one-line rationale. The next puzzle inherits it.

**Puzzle types**

| Type | What the player does | Example | Engine support |
| --- | --- | --- | --- |
| Choose | Pick one of a few discrete options | Which glow-colour for night raids over the Steaming South? | Exists (band presets) |
| Find the window | Set a value between two failure limits | Drinking time long enough for SNR, short enough not to overflow the crystal cup | Exists (well-fill flag, SNR) |
| Optimize | Maximize a result under a constraint | Most reach with an eye of the lens no wider than 120 mm | Exists |
| Diagnose | Find what is limiting a broken design | The Clockwright's prototype sees nothing past 8 km: why? | Needs the limiting-factor verdict (New physics needed) |
| Estimate | Calculate by hand first, then compare | How much heat-light does a 305 K drake emit between 3 and 5 µm? | Exists (Planck, radiometry) |
| Trade | Two requirements conflict; any choice is legal but carries forward | Wide sky-sweep coverage or long reach: the frame rate cannot give both | Exists (`irst.scan_timing`) |
| Map | Explore a 2D design space and mark the region that meets the requirement | Aperture × focal length, coloured by sighting reach | Needs 2D sweep endpoint |

**Hints** come in three tiers: a mentor's nudge, the plot to look at, and the equation that decides it. Hints cost nothing but are recorded for the insight score.

## Campaign: seven chapters

The campaign follows the signal chain from the dragon to the decision, then closes with verification. Each chapter ends in a **Proving**: a requirement checked against the whole design so far, which is where earlier choices can break.

| Chapter | Story beat | Design area | Decisions locked | Proving requirement (example) |
| --- | --- | --- | --- | --- |
| 1. The Heat of Wyrms | The guild learns that dragons glow in a light no eye sees | Phenomenology: Planck, emissivity, contrast against sky, thermal crossover | Target model understood; band chosen (MWIR or LWIR) | Pick the band that gives more contrast for a copper drake at dusk and at noon, and say why |
| 2. The Thirsty Sky | Riders report the instrument "goes blind" near the coast | Atmosphere: transmittance, path radiance, humidity, fog, rain, altitude | Band revisited if needed; patrol altitude | Meet a reach target in both the Frostmarch and the Steaming South |
| 3. Darkglass | The Lensgrinder's first darkglass is cut | Optics: aperture, focal length, f-number, diffraction, IFOV versus FOV, Fλ/d, MTF | Aperture, focal length, f-number | Pd 0.9 at the Chapter 2 range with an aperture limit set by the dragon's carry weight |
| 4. The Alchemist's Crystal | Mirelle grows the first crystal; the Ember wyrm appears | Detectors: photon versus thermal, cooling, pitch, quantum efficiency, well depth, integration time, dark current, cold shield | Detector type, pitch, integration time, cooled or not | Meet the reach without overflowing the well at noon or starving at night |
| 5. The Shivering Saddle | Mounted on a dragon, the image blurs with every wingbeat | Platform: jitter, smear, stabilization, scan timing | Gimbal grade, scan mode | Hold the Chapter 4 reach while flying; cover a 360° sky-sweep in a set revisit time |
| 6. False Wyrms | The instrument cries "dragon" at every cloud edge in the Stormwall | Signal processing: noise, threshold, false-alarm rate, frame integration, M-of-N, clutter | False-alarm allowance, frames per look, M and N | One false wyrm per hour or fewer, Pd 0.9 at range, against storm drakes in cloud |
| 7. The Dusk Patrol | The fielded wyrmsight flies the Stormwall at dusk with Old Rider Hask | Verification: uncertainty ensemble, validity envelope, the model's own limits | Final design frozen | Meet the requirement at the 90th percentile of the ensemble across the weather set; brief the Marshal on what the model cannot promise |

**Chapter 7 teaches humility.** The confidence tags already in irsense (thermal state not field-validated, clutter illustrative, radiometry unit-tested only) become story: Hask asks "how sure are you?" and the player must answer from the tags and the ensemble spread. Passing requires margin, not just a nominal pass.

**Side quests** (optional, unlocked by chapter): the Glass Sea (sea clutter and glint), the High Aeries (high-altitude, long thin paths), the Wyrmling flock (sub-pixel targets), and the Near Glow (SWIR: reflected sunlight and night airglow, where heat-sight stops being heat-sight).

## Change requests (go-backs)

A change request reopens an earlier, locked decision when something later breaks it. It is the game's version of a program ECP, delivered as a sealed letter from the Wing Marshal or an argument between mentors.

```mermaid
flowchart LR
  C1[Ch 1 Target heat] --> C2[Ch 2 Atmosphere] --> C3[Ch 3 Optics] --> C4[Ch 4 Detector] --> C5[Ch 5 Platform] --> C6[Ch 6 Processing] --> C7[Ch 7 Verification]
  C3 -. night raids .-> C1
  C4 -. cooler weight .-> C3
  C4 -. redeploy south .-> C1
  C5 -. wingbeat blur .-> C3
  C6 -. scan timing .-> C5
  C7 -. 90th-percentile miss reopens any decision .-> C1
```

The signal chain runs forward through the chapters; each coloured arrow is a scripted change request that sends the player back to a locked decision.

**Two triggers**

- **Story-driven (scripted).** The requirement changes: "The Aerie redeploys to the Steaming South" adds a humid case to every later Proving. Scripted requests are written into the campaign data and fire at a fixed point.
- **Design-driven (emergent).** A later decision makes an earlier Proving fail. For example, the frost engine's weight in Chapter 4 pushes the dragon over its carry limit, so the aperture from Chapter 3 no longer fits. These fire whenever a re-run of past Provings fails.

**How a request is built**

1. After every lock, the game re-runs every earlier Proving against the current design (cached stages make this cheap).
2. If one fails, the game ranks the locked decisions by how much each could restore it, using the sensitivity sweeps and attribution already in irsense, plus each decision's dependency list from the campaign data.
3. The request reopens only the top one or two decisions, names the failing Proving, and shows the attribution of what broke it.
4. While a decision is reopened, everything locked after it stays locked unless the change breaks it too. The ledger keeps both versions and the reason for the change.

**Scripted examples**

| Fires in | Request | Reopens | What it teaches |
| --- | --- | --- | --- |
| Chapter 3 | "Night raids begin": every Proving now includes 03:00 and the dusk crossover | Chapter 1 band choice | Contrast changes through the day; crossover |
| Chapter 4 | The frost engine adds weight past the dragon's carry limit | Chapter 3 aperture, or Chapter 4 cooled versus uncooled | SWaP couples optics and detector |
| Chapter 4 | "Redeploy to the Steaming South" | Chapter 1 band, Chapter 2 altitude | Water vapour, LWIR versus MWIR |
| Chapter 5 | Wingbeat shiver blurs the long focal length | Chapter 3 focal length | Jitter scales with IFOV; why long focal lengths need stabilization |
| Chapter 6 | M-of-N confirmation needs more glances per second than the sky-sweep allows | Chapter 5 scan mode | Search timing versus confirmation |
| Chapter 7 | The ensemble's 90th percentile misses | Any, chosen by sensitivity | Margin, and where it is cheapest to buy |

**Rules that keep it fair:** a request never reopens more than two decisions at once; the player always sees why; and every scripted request has a tested path to recovery from every reference design.

## Scoring and the SWaP-C economy

A puzzle passes when the design meets its requirement. Stars (up to three per puzzle) reward how well, on three separate axes, so a player can replay to improve one without guessing what counts.

| Axis | Measures | Source |
| --- | --- | --- |
| Margin | Requirement met with room to spare: range at Pd 0.9 divided by required range | Engine (`headline()`) |
| Thrift | SWaP-C spent against the chapter's budget | Game layer (Quartermaster's ledger) |
| Insight | Predictions correct, estimates within tolerance, hints not used | Game layer |

**SWaP-C is the currency.** The Quartermaster tracks four ledgers: weight (the dragon's carry limit), power (the frost engine and gimbal draw from a small steam boiler), size (what fits on the saddle) and cost (guild silver). Every hardware choice has a price: aperture diameter, focal length, cooled detector, larger format, finer gimbal, faster scan.

**The cost model is a game abstraction and is labelled as one.** It uses simple scaling rules (optics mass grows roughly with aperture cubed, a cooled detector adds a fixed weight and power, a finer gimbal costs more per microradian removed). These rules live in a separate file (`wyrmsight/economy.yaml`), never in the physics engine, and the UI marks every SWaP-C number with a coin icon so it is never mistaken for an engine result.

**End of campaign.** The player's final instrument is shown beside three reference designs written by the guild masters (a thrifty one, a long-reach one, a balanced one), with a side-by-side plot of reach across the weather set. The design ledger exports as a short trade study: every decision, its rationale, every change request and what it cost.

## Architecture in irsense

Wyrmsight is a new view and a new data package on top of the existing engine. The physics modules do not change for the game; the game only reads configurations, sets keys, and reads results.

This section records the design-level decisions only; modules, data formats, state machine, APIs, persistence, tooling, performance and tests are specified in `WYRMSIGHT_TECHNICAL_DESIGN.md`.

**New pieces**

| Piece | Location | Job |
| --- | --- | --- |
| Campaign data | `src/irsense/wyrmsight/campaign/*.yaml` | Chapters, puzzles, Provings, change requests, story text |
| Lexicon | `src/irsense/wyrmsight/lexicon.yaml` | Guild term to real term to config key |
| Economy | `src/irsense/wyrmsight/economy.yaml` | SWaP-C prices and chapter budgets |
| Judge | `src/irsense/wyrmsight/judge.py` | Evaluates a design against a puzzle's requirement; returns pass, margin, stars, and the attribution for the debrief |
| Ledger | `src/irsense/wyrmsight/ledger.py` | The design as an ordered stack of config diffs with rationale; replays to the current config; exports the trade study |
| Change-request engine | `src/irsense/wyrmsight/requests.py` | Re-runs earlier Provings after each lock; ranks decisions to reopen by sensitivity and dependency |
| API | `irsense_server/app.py`: `/api/wyrmsight/*` | Campaign, puzzle, judge, ledger and request endpoints |
| Frontend view | `web/src/wyrmsight/`, `/?view=wyrmsight` | Brief, predict, design, debrief and ledger panels; reuses `Controls`, the plots and `Explain` |

**The design is a ledger, not a form.** The current config is always the defaults plus every locked diff, in order. This reuses the URL format (config as a diff from the defaults) and makes save, share, undo and go-backs the same operation: replaying the ledger with one entry changed.

**Puzzle schema (draft)**

```yaml
id: ch1-p3-dusk-band
chapter: 1
type: choose                 # choose | window | optimize | diagnose | estimate | trade | map
page: irst                   # irst | imager
title: The crossing hour
mentor: weather-scholar
brief: >
  Riders patrol from noon until full dark. Which glow-colour keeps
  the copper drake brightest against the sky at both ends of the patrol?
base: {}                     # overrides on the ledger, applied before the puzzle
unlocked:                    # the only keys the player may change
  - key: band
    choices: [MWIR, LWIR]
steps:                       # conditions every candidate is judged under
  - {label: noon, overrides: {site: {local_hour: 12.0}}}
  - {label: dusk, overrides: {site: {local_hour: 19.3}}}
predict:
  kind: choice
  prompt: Which band wins at dusk?
requirement:                 # checked against judge results, all steps
  - {metric: range_pd90_km, op: ">=", value: 20.0}
stars:
  margin: [1.1, 1.3, 1.6]    # range / required for 1, 2, 3 stars
  thrift: [1.0, 0.8, 0.6]    # SWaP-C spent / budget
debrief:
  explain: [spectra, contrast_vs_time]   # explain.py keys
  misconceptions:
    lwir-always-thermal: >
      LWIR holds more of a warm body's emission, but contrast, not total
      emission, decides detection.
locks: [band]
depends_on: []
reopened_by: [cr-night-raids, cr-steaming-south]
test:                        # CI: the puzzle must be fair
  reference_solution: {band: MWIR}
  must_fail: [{band: SWIR}]
```

**Tests**

- Every puzzle is solvable: its reference solution passes from the reference ledger of every earlier chapter.
- Every puzzle is not trivial: each `must_fail` design fails.
- Every scripted change request has a tested recovery path from each reference design.
- Every unlocked key, lexicon key and explainer key exists in the control schema (extends `tests/test_explain.py`).
- No puzzle's required designs trip the validity envelope (`validity.py`): an amber badge in a puzzle is a content bug.
- Story claims are checked like guided-scenario claims (extends `tests/test_scenarios.py`).

**Frontend flow:** the existing control rail filters to the puzzle's unlocked keys; plots unlock chapter by chapter, so a new plot is a reward; the Explain drawer becomes the mentor's Real physics panel; the What-changed chip becomes the debrief's attribution.

## New physics needed

Most of the campaign runs on what irsense already computes. The items below are engine work the game depends on; each follows the repository's existing rule of a unit test at its limits and a confidence tag in `explain.py`. Slice one needs none of them.

| Feature | Needed by | What it adds | Notes |
| --- | --- | --- | --- |
| Limiting-factor verdict | Chapters 3–7, Diagnose puzzles | One label per design and range: contrast, atmosphere, diffraction, turbulence, jitter, background-limited, detector noise, well capacity, clutter | Built from existing stage outputs and attribution; the most valuable single addition for teaching |
| 2D design-space sweep | Map puzzles | Range at Pd 0.9 over a grid of two keys, as a background job | Extends `sweeps.py` and the sweep job API; needs a grid limit for latency |
| Multi-part source | Breeds with aspect and wings | Source as a sum of parts (body, wings, head) with their own temperature, area and emissivity, varying with aspect | The imager page already has faces and a hot spot; the IRST page has one grey body |
| Spectral plume | Ember wyrm | Hot-gas emission bands (CO₂ near 4.3 µm, H₂O near 2.7 µm) instead of a grey body, so the atmosphere's absorption of the line centre shows | Needs a simple band-emission model and a confidence tag of "illustrative" |
| Readout model | Chapters 4–6 | Maximum frame rate from output count, pixel clock and window size; frame period at least integration plus readout (integrate-then-read) or the longer of the two (integrate-while-read) | Today `detection.frame_rate_hz` is a free input up to 10 kHz, limited only by integration time ≤ frame period; a small change, wanted before Chapter 4 |
| Periodic jitter | Chapter 5 wingbeat | Sinusoidal line-of-sight motion at a set frequency and amplitude, beside the existing random jitter | Standard closed-form MTF (Bessel function for sinusoidal motion when the period is short compared with integration); low-frequency motion becomes smear or frame-to-frame wander instead |
| Rolling readout | Chapter 5, optional puzzle "The Wobbling Wyrm" | Row-time offset under line-of-sight motion: image skew and row-dependent timestamps, against snapshot (global) integration | Typically cooled photon detectors integrate as a snapshot and microbolometers read out row by row; lower priority |
| Platform SWaP hooks | Economy | Engine outputs the game prices: aperture, focal length, cooler on or off, format, scan rate | Read-only; no cost model in the engine |

**Out of scope for the engine:** the cost model, the story, and dragon biology. Those stay in the game layer so the engine remains a sensor model anyone can use without the game.

## Grading fidelity

The engine can grade Chapters 1 and 2 today; Chapters 3 to 7 each need specific engine or game-layer work before their grades can be trusted. Grading needs consistency and correct ranking of designs, not absolute accuracy, because every requirement is computed by the same engine that grades the answer.

**What already makes it a fair grader**

- Deterministic: Pd is analytic (`norm.sf` with M-of-N in `irst.py`), and the uncertainty ensemble uses a fixed Latin-hypercube seed. The same design always gets the same grade.
- Fast enough for live play, within the latency budgets in `tests/test_latency.py`.
- The validity envelope (`validity.py`) already flags inputs outside what the model was fitted or checked for.
- Fictional targets remove the engine's largest error source: target temperature (±3–5 K, not field-validated) is set by the breed, not predicted.

**By chapter**

| Chapter | Gradeable today | Gap | Closed by |
| --- | --- | --- | --- |
| 1. The Heat of Wyrms | Yes | None for band choice and crossover | — |
| 2. The Thirsty Sky | Yes | None; transmittance is the one part checked against held-out LBLRTM paths | — |
| 3. Darkglass | Partly | Optimize puzzles reward unrealistic optics (see free lunches) | Game-layer design rules; validity envelope as a hard gate |
| 4. The Alchemist's Crystal | Partly | Cooler is a SWaP-C item only; Ember wyrm plume and aspect-dependent signature not modelled | Spectral plume; multi-part source; cold-shield rule tied to detector choice; readout model to clamp frame rate |
| 5. The Shivering Saddle | Partly | Only random jitter; wingbeat is periodic | Periodic jitter model; rolling readout for the optional skew puzzle |
| 6. False Wyrms | Illustrative | False-alarm threshold assumes Gaussian tails; real cloud clutter has heavier tails, so M-of-N and thresholds grade too generously | Heavy-tailed clutter threshold option, or tag Chapter 6 grades as illustrative |
| 7. The Dusk Patrol | No | The ensemble in `uncertainty.py` is built on the imager engine, not the IRST page; a 90th percentile from 12 members is coarse | IRST ensemble; grade on 32 members or define the grade as worst of N |
| Diagnose puzzles (any chapter) | No | No single limiting-factor answer to grade against | Limiting-factor verdict |

**Free lunches: independent inputs that reality couples**

Optimize puzzles will find these at once. Each is closed by a game-layer design rule, labelled as a rule of thumb in `wyrmsight/economy.yaml`, and later promoted to an optional coupled model in the engine if it proves useful outside the game.

| Input | Exploit | Design rule |
| --- | --- | --- |
| `optics.wfe_rms_waves_at_band_center` | Fast optics (f/0.8) with no loss of image quality | Wavefront-error floor that rises as the f-number falls and the aperture grows |
| `optics.cold_shield_efficiency` | Perfect stray-light rejection at any f-number | Set by the detector and dewar choice, not a slider |
| `optics.jitter_urad_rms` | Zero jitter for free | Set by the gimbal grade, which is priced in SWaP-C |
| `optics.transmission` | Perfect optics for free | Set by element count and coating grade |
| Detector format and pitch | Huge arrays with no penalty | Format and pitch priced in SWaP-C |
| `detection.frame_rate_hz` | Kilohertz frame rates on any format, so frame stacking is free | Clamped by the readout model (New physics needed); until it exists, a game-layer cap of pixel rate divided by pixel count, with windowing as the way to go faster |

**SWIR** (the Near Glow side quest) stays ungraded or illustrative: its solar scatter, reflectance and night-sky models have not been compared with a reference.

**Order of work:** design rules and the validity gate (unlocks Chapter 3), then the limiting-factor verdict (Diagnose puzzles in every chapter), the readout model, periodic jitter and the multi-part source with plume (Chapters 4–5), the heavy-tailed clutter threshold (Chapter 6), and the IRST ensemble (Chapter 7).

## Slice one: puzzle list

Slice one is Chapters 1 and 2: six puzzles, two Provings and one change request, using only what irsense computes today. Its job is to answer one question before the other five chapters are written: is the predict, design, debrief loop fun and does it teach?

| # | Title | Type | Page | Unlocked | Requirement | Concept | Builds on |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1.1 | Can Heat Be Seen? | Estimate | IRST | none (slate only) | Estimate the share of a 305 K drake's emission in 3–5 µm and in 8–12 µm, within 25% | Planck curve, Wien peak near 9.5 µm | `radiometry.py` |
| 1.2 | Brightest Is Not Best | Choose | IRST | band | Higher range at Pd 0.9 against clear sky at noon | Contrast against the sky, not total emission, sets detection | Band presets |
| 1.3 | The Roosting Drake | Find the window | Imager | `site.local_hour` | Mark the hours when a drake perched on sunlit rock is hardest to see | Thermal crossover | Plot 4, the `crossover` guided scenario |
| 2.1 | The Thirsty Sky | Choose | IRST | band | Meet the reach in the Steaming South, then predict whether it holds in the Frostmarch | Water-vapour absorption, MWIR versus LWIR | The `humid-band` guided scenario |
| 2.2 | Valley Fog | Estimate | IRST | none | Predict the share of clear-air reach that survives a 200 m fog layer | Extinction, path length in a layer | The `fog` guided scenario |
| 2.3 | Climb Above It | Optimize | IRST | `geometry.sensor_altitude_m` | Lowest patrol altitude that meets the reach in humid, hazy air | Path through the boundary layer, thinner air aloft | Sensor and source altitude |

**Provings**

- **Chapter 1 Proving** locks the band, with the player's written reason.
- **Chapter 2 Proving** requires the reach in both the Frostmarch and the Steaming South at the locked band and altitude.

**The change request.** "The Aerie redeploys to the Steaming South" arrives as Chapter 2 opens (the full campaign holds it until Chapter 4; the slice brings it forward so one change request can be playtested). If the band locked in Chapter 1 cannot meet the Chapter 2 Proving in humid air, the request reopens it, shows the attribution (transmission loss is the dominant term), and the Weather-Scholar and the Alchemist argue it out. Players who chose well see the request pass with a note on why their choice held.

**Numbers come from the engine.** Every requirement value and reference answer in this table is a placeholder until it is set from engine runs and checked by the puzzle tests; no claim in the story may state a direction the tests have not confirmed.

**Done when:** six puzzles playable end to end in `/?view=wyrmsight`; the ledger saves, shares and replays; the change request fires and recovers; all puzzle tests pass in CI; and three people new to infrared play it and can explain afterwards why the band choice depends on humidity.

## Risks and open questions

**Risks**

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Theme overwhelms the physics | Players remember dragons, not detection range | Real physics panel on every debrief; Lens toggle; real units always shown |
| Puzzles drift from the engine as physics improves | Story claims become false after an engine change | Puzzle tests in CI: reference solutions, must-fail designs, tested story claims |
| Change requests feel punishing | Players quit when old work is undone | At most two decisions reopened; attribution shown; ledger keeps the old version; well-chosen designs get credit |
| Engine latency in the loop | Prediction-reveal loses its moment | Puzzles pick range grids and fidelity within the existing latency budgets; preview first |
| Cost model mistaken for physics | Players learn false SWaP rules | Separate file, coin icon, codex note that the economy is invented |
| Export-control exposure of design-trade content | Public repository carries sensor trade studies | Generic, textbook-level physics only; fantasy targets; review with export compliance before publishing chapters 5–7 |

**Open questions**

- Is Wyrmsight part of the irsense repository, or a separate package that depends on it?
- Single player only, or a classroom mode where an instructor sees each player's ledger and predictions?
- Should players be able to skip story text entirely (a "just the engineering" mode)?
- Art direction: illustrated mentors and breeds, or a text-and-plots style that matches the current app?
- Does Chapter 4 cover both cooled and uncooled paths fully, or steer toward one and leave the other as a side quest?
- Where does target identification (the imager page's task probability) fit: a Chapter 8, or a side quest about telling a rider's dragon from a wild one?
