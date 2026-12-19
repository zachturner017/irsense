# Third-party software

## Shipped in `web/dist/` (bundled into the built frontend)

These are compiled into `web/dist/assets/*.js` and `*.css` and served by `irsense serve`. Nothing is
loaded from a CDN; the page makes no request to any host but the server it came from.

| Package | Version | License | Source |
|---|---|---|---|
| react | 19.3.1 | MIT, © Meta Platforms, Inc. and affiliates | https://github.com/facebook/react |
| react-dom | 19.3.1 | MIT, © Meta Platforms, Inc. and affiliates | https://github.com/facebook/react |
| scheduler (dependency of react-dom) | 0.28.0 | MIT, © Meta Platforms, Inc. and affiliates | https://github.com/facebook/react |
| uPlot (JS and `uPlot.min.css`) | 1.6.32 | MIT, © 2022 Leon Sorokin | https://github.com/leeoniya/uPlot |
| KaTeX (JS, `katex.min.css` and its woff2 math fonts) | 0.19.1 | MIT, © 2013-2020 Khan Academy and other contributors | https://github.com/KaTeX/KaTeX |

KaTeX renders the equations in the "How this is computed" drawer. It is a separate chunk
(`tex-*.js`, `tex-*.css`) loaded the first time a drawer opens. Its 20 math fonts (`KaTeX_*.woff2`)
are served from `web/dist/assets/` and covered by the KaTeX licence (the package's `LICENSE` file
names no separate font licence). The build keeps only the woff2 copies (`web/vite.config.ts`). The
UI text uses the operating system's fonts; no other fonts or icons are bundled.

### Wyrmsight art

| File | What it is | Source and terms |
| --- | --- | --- |
| `web/public/wyrmsight/art/backdrop/aerie-dusk-{840,1680}.webp` | Art B1, the Aerie ledge at dusk, shown above the Prologue and Chapter 1 cards | Made by the project owner with an image generator from the prompt in the Wyrmsight art brief, then converted to WebP. The generator and its terms are not recorded yet (art brief, section 6.4). |
| `web/public/wyrmsight/art/drake/copper-drake-perched-{480,960}.webp` | Art D1, the copper drake perched with wings folded, on the Chapter 1 ledge | Made by the project owner with an image generator (`d1-perched-wings-folded.jpg`), cut out from its grey background with rembg (isnet-general-use, a local build step, not shipped) and converted to WebP. Generator terms not recorded yet. |
| `web/public/wyrmsight/art/drake/copper-drake-perched-heat-480.webp` | D1's heat mask: the cut-out's silhouette in flat white, lit by the game in the heat-glass view | Derived from the D1 cut-out above. |
| `web/public/wyrmsight/art/drake/copper-drake-wings-raised-{600,1200}.webp` | The wings-raised drake (candidate for D6), over the Chapter 1 end | Made by the project owner with an image generator (`d6-candidate-wings-spread.jpg`), cut out with rembg and converted to WebP. Generator terms not recorded yet. |
| `web/public/wyrmsight/art/lens/heat-glass-round-{320,640}.webp` | Art L1, the brass heat-glass lens frame with a transparent aperture | Made by the project owner with an image generator (`l1-lens-frame-round-v2.jpg`), cut out with rembg, aperture cut to transparency, converted to WebP. Generator terms not recorded yet. |

## Frontend build and test tools (not shipped)

Pinned in `web/package.json` and `web/package-lock.json`: TypeScript, Vite, @vitejs/plugin-react,
@types/react, @types/react-dom and @playwright/test (Apache-2.0), and @axe-core/playwright with axe-core
(MPL-2.0; the accessibility checks in `web/e2e/a11y.spec.ts`). They run only at build or test time and are not
bundled into `web/dist/`.

## Python runtime dependencies

Pinned in `requirements-lock.txt`. Licenses as declared in each package's metadata:

| Package | License |
|---|---|
| numpy | BSD-3-Clause (with bundled 0BSD, MIT, Zlib parts) |
| scipy | BSD-3-Clause |
| matplotlib (reports only) | PSF-based matplotlib license |
| pyyaml | MIT |
| fastapi | MIT |
| starlette | BSD-3-Clause |
| uvicorn | BSD-3-Clause |
| websockets | BSD-3-Clause |
| pydantic, pydantic-core | MIT |
| anyio | MIT |
| click, h11, idna | BSD-3-Clause, MIT, BSD-3-Clause |
| opentelemetry-api (FastAPI dependency; no-op without an SDK, which is not installed) | Apache-2.0 |
| contourpy, cycler, kiwisolver, fonttools, pillow, pyparsing, python-dateutil, six, packaging (matplotlib's dependencies) | BSD / MIT / MIT-CMU / Apache-2.0 as declared |
| certifi (transitive) | MPL-2.0 |

Test-only: pytest (MIT), httpx and httpcore (BSD-3-Clause).

## Data

`src/irsense/data/*.npz` hold the six AFGL standard atmosphere profiles, molecular band-model
parameters this project fitted to LOWTRAN7 (US Air Force Geophysics Laboratory) transmittance, and
held-out LOWTRAN7 paths used by `irsense validate`. `scripts/build_lowtran_data.py` regenerates them;
the README's model table lists the sources.

## Reference-model tools (Phase 4; not shipped, not vendored)

Used only offline by `scripts/` to compute reference transmittances. None of their source, line data or
binary output is committed; only fitted coefficients and summary numbers are.

| Tool / data | Version (commit) | Licence |
|---|---|---|
| LBLRTM (AER) | v12.17 (48d7836); includes MT_CKD 4.3 water-vapour continuum module | AER licence: scientific and research use; redistribution allowed with the notice and acknowledgement; no incorporation into proprietary or commercial products offered for sale without AER's written consent |
| LNFL (AER) | v3.2 (e79c278) | same AER licence |
| AER line file | v3.9 (Zenodo record 18881607; HITRAN parameters with AER modifications) | same AER licence; HITRAN is the upstream source |
| aer_rt_utils (AER, Fortran utility sources used for the build) | cloned at build time; hash recorded per run in `docs/VALIDATION.md` | AER licence |

### Shipped LBLRTM-derived reference file (decision: ship inside the package)

`src/irsense/data/lblrtm_validation.npz` (added in Phase 4) holds band-mean transmittances computed with the
tools above, for held-out paths only, plus the geometry of each path. It contains no line parameters. The
notice below is reproduced verbatim, as the AER licence requires of copies, and is also stored inside the
file under the key `notice`.

> Copyright (c) Atmospheric and Environmental Research, Inc., 2020. All rights reserved. Atmospheric and
> Environmental Research, Inc. (AER) grants USER the right to download, install, use and copy this database
> for scientific and research purposes only. This database may be redistributed as long as this copyright
> notice is reproduced on any copy made and appropriate acknowledgment is given to AER. This database or any
> modified version of this database may not be incorporated into any proprietary product or commercial
> product offered for sale without express written consent of AER. This database is provided as is without
> any express or implied warranties.

Acknowledgement: reference transmittances were computed with LBLRTM (Clough et al., 2005, JQSRT 91, 233)
using the AER line file v3.9 and the MT_CKD water-vapour continuum, developed at AER.

Consequences to keep in view:

* The AER terms are for scientific and research use and forbid incorporating the data into a proprietary or
  commercial product offered for sale without AER's written consent. This project is a teaching tool; anyone
  who packages it commercially must obtain that consent or remove the file (the model works without it,
  and `irsense validate --reference lblrtm` then reports that no reference is installed).
* The AER line file starts from HITRAN parameters. HITRAN's own terms were not read (its site was not
  reachable from the build environment), so this entry rests on the AER licence text only.
* Fitted band-model coefficients (`molecular_band_model.npz`) are this project's fit to the reference
  spectra, not AER data; they carry no AER line parameters.

## Data files derived from third-party sources (Phase 5)

| File | Source | Terms |
|---|---|---|
| `src/irsense/data/solar_exo.npz` | The "extraterrestrial" column of the ASTM G173-03 reference spectra published by NREL (derived from SMARTS v2.9.2), 280–4000 nm, W m⁻² nm⁻¹ at 1 AU. The copy used came from the BSD-3-Clause Python package pvlib 0.16.1 (`pvlib/data/ASTMG173.csv`), which redistributes NREL's file; `scripts/extract_solar.py` stores it unchanged. | NREL publishes the file for public use. I did not read ASTM's own terms for the standard G173-03, only the BSD licence of the pvlib copy. pvlib is not a dependency. |

The reflectance tables in `src/irsense/scene.py` are my own construction from published spectral shapes
(docs/MATERIALS.md); no third-party data is copied.
