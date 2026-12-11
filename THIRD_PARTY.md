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
UI text uses the operating system's fonts; no other fonts, icons or images are bundled.

## Frontend build and test tools (not shipped)

Pinned in `web/package.json` and `web/package-lock.json`: TypeScript, Vite, @vitejs/plugin-react,
@types/react, @types/react-dom and @playwright/test (Apache-2.0). They run only at build or test
time.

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

Redistribution consequence: the repository ships fitted band-model coefficients, not line data. Whether the
held-out transmittance table may be committed is a question for the licence reading recorded in
`docs/VALIDATION.md` before it is done; until then `irsense validate` against LBLRTM needs a local run.
