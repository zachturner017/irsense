"""HTTP + WebSocket API over the irsense engine.

Endpoints (all JSON unless noted)::

    GET  /api/health
    GET  /api/schema                    control schema generated from irsense.config
    GET  /api/explain                   per-plot equations, config keys, functions, confidence tags
    POST /api/attribute                 {old, new, detail_km?} -> change in range at Pd 0.9 split by stage
    GET  /api/guided                    guided scenarios (claims checked in CI by tests/test_scenarios.py)
    GET  /api/presets                   illustrative example configurations (and their scenarios)
    POST /api/evaluate                  {config, ranges_km?, fidelity?} -> result + provenance
    WS   /api/stream                    {id, config, ranges_km?, detail?, attribute_from?, ensemble?} ->
                                        preview result, then full result, then (if asked) the change
                                        since attribute_from split by stage and an uncertainty ensemble
                                        of the given size; a newer request on the same socket cancels
                                        the older one
    POST /api/sweep                     {config, parameter, values, metric, range_km?, fidelity?} -> {job_id}
    POST /api/sensitivity               {config, keys?} -> {job_id}; curves of range at Pd 0.9 per control
                                        (poll GET /api/sweep/{job_id}; partial curves while running)
    GET  /api/sweep/{job_id}            progress and, when done, the sweep result
    DELETE /api/sweep/{job_id}          cancel a running sweep
    GET|POST /api/export/{csv|yaml}     config in (query parameter ``config`` as JSON, or JSON body) -> file
    POST /api/import/yaml               YAML config text -> {config, dropped}; validated, scenarios dropped
    /api/wyrmsight/*                    the Wyrmsight game (wyrmsight_api.py)

Every request is validated by :meth:`irsense.config.Config.validate`, the same validation the CLI
uses, plus API limits (no server-side file paths, capped range points and sweep sizes).
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response

import irsense
from irsense import attribution, cache, engine, explain, guided, sensitivity, uncertainty, validity
from irsense import irst
from irsense.config import Config, control_schema
from irsense.irst_config import IrstConfig, irst_control_schema
from irsense.provenance import provenance

from .jobs import JobManager, TooManyJobs

MAX_RANGES = 400
MAX_SWEEP_VALUES = 64
MAX_BODY_BYTES = 1_000_000
MAX_CONCURRENT_JOBS = 2
IRST_MAX_RANGES = 120           # the IRST schema's range_num limit; 400 ranges take about 16 s
IRST_MAX_QUEUED = 6             # IRST requests waiting for one of the two compute slots before the server answers 429
BACKGROUND_IDLE_S = 0.3         # idle time after a full result before attribution / ensemble start


class ApiError(ValueError):
    """A request the API refuses (422)."""


# ============================================================================ request parsing
def parse_config(raw: Any) -> Config:
    """Build a validated Config from a (partial) dict; keys left out take their defaults."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ApiError("config must be a JSON object")
    scene = raw.get("scene")
    if isinstance(scene, dict) and scene.get("materials"):
        raise ApiError("scene.materials (CSV files on the server) is not accepted by the API")
    if raw.get("scenarios"):
        raise ApiError("scenarios are not accepted by the API: send each scenario as its own config")
    try:
        return Config.from_dict(raw)
    except (ValueError, TypeError) as e:
        raise ApiError(str(e)) from None


def parse_ranges(raw: Any) -> np.ndarray | None:
    if raw is None:
        return None
    if not isinstance(raw, list) or not raw or len(raw) > MAX_RANGES:
        raise ApiError(f"ranges_km must be a list of 1..{MAX_RANGES} numbers")
    try:
        r = np.asarray(raw, float)
    except (TypeError, ValueError):
        raise ApiError("ranges_km must hold numbers") from None
    if not np.all(np.isfinite(r)) or np.any(r <= 0) or np.any(r > 300):
        raise ApiError("ranges_km values must be in (0, 300] km")
    if np.any(np.diff(r) <= 0):
        raise ApiError("ranges_km must be strictly increasing")
    return r


def parse_fidelity(raw: Any) -> str:
    f = raw or "full"
    if f not in engine.FIDELITIES:
        raise ApiError(f"fidelity must be one of {list(engine.FIDELITIES)}")
    return f


MAX_IMAGE_PX = 128


def parse_detail(raw: Any) -> dict | None:
    """``{"range_km": float | null, "seed": int}``; null/absent range -> default detail range."""
    if raw is None or raw is False:
        return None
    if raw is True:
        raw = {}
    if not isinstance(raw, dict) or set(raw) - {"range_km", "seed"}:
        raise ApiError("detail must be an object with optional range_km and seed")
    R, seed = raw.get("range_km"), raw.get("seed", 1)
    if R is not None and (not isinstance(R, (int, float)) or isinstance(R, bool) or not 0 < R <= 300):
        raise ApiError("detail.range_km must be in (0, 300] km")
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed < 2 ** 31:
        raise ApiError("detail.seed must be a non-negative integer")
    return dict(range_km=None if R is None else float(R), seed=seed)


def _crop(a: np.ndarray, n: int = MAX_IMAGE_PX) -> np.ndarray:
    r0 = max(0, (a.shape[0] - n) // 2); c0 = max(0, (a.shape[1] - n) // 2)
    return a[r0:r0 + n, c0:c0 + n]


def compute(cfg: Config, ranges, fidelity: str, detail_req: dict | None, cancel=None) -> dict:
    """Evaluate, then (optionally) the single-range detail and the diurnal curves; JSON-able.

    The thermal and atmosphere stages are resolved once at the requested fidelity and shared, so a
    preview never waits for a full-fidelity thermal spin-up for its detail or diurnal plots.
    """
    t0 = time.perf_counter()
    thermal, hit_th = engine.thermal_stage(cfg, fidelity)
    t1 = time.perf_counter()
    if cancel is not None and cancel():
        raise engine.Cancelled()
    atmos, hit_at = engine.atmos_stage(cfg)
    t2 = time.perf_counter()
    res = engine.evaluate(cfg, ranges, fidelity=fidelity, cancel=cancel, thermal=thermal, atmos=atmos)
    res.timing.update(thermal_ms=1e3 * (t1 - t0), atmosphere_ms=1e3 * (t2 - t1), thermal_cached=hit_th,
                      atmosphere_cached=hit_at)
    res.timing["total_ms"] = res.timing["total_ms"] + 1e3 * (t2 - t0)
    out = dict(result=engine.results_to_dict(res), provenance=provenance(cfg),
               validity=validity.check(cfg) + validity.result_notices(res))
    if detail_req is not None:
        if cancel is not None and cancel():
            raise engine.Cancelled()
        t3 = time.perf_counter()
        R = detail_req["range_km"] or engine.default_detail_range(cfg)
        d = engine.detail(cfg, R, seed=detail_req["seed"], thermal=thermal, atmos=atmos)
        if d.get("valid"):
            im = d["image"]
            im["pixels"] = _crop(np.asarray(im["pixels"]))
            im["shape"] = list(im["pixels"].shape)
            im.pop("mean", None); im.pop("target_fraction", None)
        out["detail"] = engine._jsonable(d)
        out["diurnal"] = engine._jsonable(engine.diurnal(cfg, thermal))
        out["result"]["timing"]["detail_ms"] = 1e3 * (time.perf_counter() - t3)
    return out


# ============================================================================ presets
def _asset_dir(source_tree: Path, bundled: str) -> Path:
    """The source-tree directory when it exists (checkout or editable install), else the copy bundled into the package by setup.py."""
    return source_tree if source_tree.is_dir() else Path(__file__).resolve().parent / "_bundle" / bundled


def presets_dir() -> Path:
    env = os.environ.get("IRSENSE_PRESETS_DIR")
    if env:
        return Path(env)
    return _asset_dir(Path(irsense.__file__).resolve().parents[2] / "configs", "configs")


def load_presets() -> list[dict]:
    """Example configs (labelled illustrative) and one preset per named scenario in them."""
    out = []
    for p in sorted(presets_dir().glob("*.yaml")):
        try:
            base = Config.from_yaml(p)
        except (OSError, ValueError):
            continue
        if base.scene.materials:
            continue
        out.append(dict(id=p.stem, name=base.name, illustrative=True, config=base.with_overrides({}).to_dict()))
        for s in base.scenarios:
            s = dict(s)
            sname = s.pop("name", "scenario")
            out.append(dict(id=f"{p.stem}:{sname}", name=f"{base.name} — {sname}", illustrative=True,
                            config=base.with_overrides(s).to_dict()))
    for item in out:
        item["config"].pop("scenarios", None)
    return out


def parse_irst_config(raw: Any) -> IrstConfig:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ApiError("config must be a JSON object")
    try:
        return IrstConfig.from_dict(raw)
    except (ValueError, TypeError) as e:
        raise ApiError(str(e)) from None


def load_irst_presets() -> list[dict]:
    out = []
    for p in sorted((presets_dir() / "irst").glob("*.yaml")):
        try:
            d = yaml.safe_load(p.read_text()) or {}
            cfg = IrstConfig.from_dict(d)
        except (OSError, ValueError, yaml.YAMLError):
            continue
        out.append(dict(id=p.stem, name=cfg.name, illustrative=True, config=cfg.to_dict()))
    return out


# ============================================================================ app
def create_app(static_dir: str | Path | None = None) -> FastAPI:
    # docs_url/redoc_url off: FastAPI's doc pages load Swagger/ReDoc from a CDN, which breaks offline use
    app = FastAPI(title="irsense", version=irsense.__version__, docs_url=None, redoc_url=None,
                  openapi_url="/api/openapi.json")
    jobs = JobManager(max_running=MAX_CONCURRENT_JOBS)
    app.state.jobs = jobs
    # sensitivity curves are background decoration: one at a time, a newer request replaces the old one,
    # and they never use the slots that explicit sweeps need
    sens_jobs = JobManager(max_running=1)
    sens_last: list = []

    @app.exception_handler(ApiError)
    async def _api_error(_req: Request, exc: ApiError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.middleware("http")
    async def _limit_body(request: Request, call_next):
        length = request.headers.get("content-length")
        if length is not None and length.isdigit() and int(length) > MAX_BODY_BYTES:
            return JSONResponse(status_code=413, content={"detail": f"request body over {MAX_BODY_BYTES} bytes"})
        return await call_next(request)

    async def _json_body(request: Request) -> dict:
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, f"request body over {MAX_BODY_BYTES} bytes")
        try:
            data = json.loads(body or b"{}")
        except json.JSONDecodeError as e:
            raise ApiError(f"invalid JSON: {e}") from None
        if not isinstance(data, dict):
            raise ApiError("request body must be a JSON object")
        return data

    # ------------------------------------------------------------------ metadata
    @app.get("/api/health")
    def health():
        return dict(status="ok", version=irsense.__version__, caches=cache.stats())

    @app.get("/api/schema")
    def schema():
        return control_schema()

    @app.get("/api/explain")
    async def explain_all():
        # the LOWTRAN7 comparison behind the confidence tags takes about a second once, then is cached
        return await asyncio.to_thread(explain.all_explainers)

    @app.get("/api/irst/schema")
    def irst_schema():
        return irst_control_schema()

    @app.get("/api/irst/presets")
    def irst_presets():
        return dict(presets=load_irst_presets())

    irst_slots = asyncio.Semaphore(2)
    irst_waiting = [0]

    async def irst_compute(fn, *args, **kw):
        """Run an IRST computation in a thread, two at a time; answer 429 when too many are already waiting."""
        if irst_slots.locked() and irst_waiting[0] >= IRST_MAX_QUEUED:
            raise HTTPException(429, "the IRST calculation queue is full; try again in a moment")
        irst_waiting[0] += 1
        try:
            async with irst_slots:
                return await asyncio.to_thread(fn, *args, **kw)
        finally:
            irst_waiting[0] -= 1

    @app.post("/api/irst/evaluate")
    async def irst_evaluate(request: Request):
        body = await _json_body(request)
        cfg = parse_irst_config(body.get("config"))
        ranges = parse_ranges(body.get("ranges_km"))
        if ranges is not None and len(ranges) > IRST_MAX_RANGES:
            raise ApiError(f"ranges_km must hold at most {IRST_MAX_RANGES} values on the IRST page")
        dr = body.get("detail_range_km")
        if dr is not None and not (isinstance(dr, (int, float)) and 0 < dr <= 300):
            raise ApiError("detail_range_km must be in (0, 300] km")
        res = await irst_compute(irst.evaluate, cfg, ranges, detail_range_km=dr)
        res["provenance"] = provenance(irst.to_imager_config(cfg))
        return res

    shootout_lock = asyncio.Lock()

    @app.post("/api/irst/shootout")
    async def irst_shootout(request: Request):
        body = await _json_body(request)
        cfg = parse_irst_config(body.get("config"))
        async with shootout_lock:                      # four atmosphere evaluations: one request at a time
            bands = await irst_compute(irst.band_shootout, cfg)
        return engine._jsonable(dict(bands=bands, note="Generic detector-family defaults per band; same source, geometry, optics and detection settings."))

    @app.post("/api/irst/image")
    async def irst_image(request: Request):
        body = await _json_body(request)
        cfg = parse_irst_config(body.get("config"))
        rng_km, seed, size = body.get("range_km"), body.get("seed", 1), body.get("size", 64)
        if not (isinstance(rng_km, (int, float)) and 0 < rng_km <= 300):
            raise ApiError("range_km must be in (0, 300] km")
        if not (isinstance(seed, int) and 0 <= seed < 2 ** 31) or isinstance(seed, bool):
            raise ApiError("seed must be a non-negative integer")
        if not (isinstance(size, int) and 16 <= size <= 128 and size % 2 == 0) or isinstance(size, bool):
            raise ApiError("size must be an even integer in 16..128")
        try:
            return await irst_compute(irst.render_sky_image, cfg, float(rng_km), seed, size)
        except ValueError as e:
            raise ApiError(str(e)) from None

    @app.get("/api/guided")
    def guided_scenarios():
        return dict(scenarios=guided.public())

    @app.get("/api/presets")
    def presets():
        from irsense.bands import BAND_PRESETS
        return dict(presets=load_presets(), band_presets=BAND_PRESETS)

    # ------------------------------------------------------------------ evaluation
    @app.post("/api/evaluate")
    async def evaluate(request: Request):
        body = await _json_body(request)
        cfg = parse_config(body.get("config"))
        ranges = parse_ranges(body.get("ranges_km"))
        fidelity = parse_fidelity(body.get("fidelity"))
        det = parse_detail(body.get("detail"))
        return await asyncio.to_thread(compute, cfg, ranges, fidelity, det)

    @app.websocket("/api/stream")
    async def stream(ws: WebSocket):
        await ws.accept()
        state = {"latest": None}
        wake = asyncio.Event()
        pending: dict = {}

        async def worker():
            while True:
                await wake.wait()
                wake.clear()
                req = pending.pop("req", None)
                if req is None:
                    continue
                rid, cfg, ranges, fidelities, det, attr_from, ens = req
                done = 0
                for fid in fidelities:
                    if state["latest"] != rid:
                        break
                    try:
                        payload = await asyncio.to_thread(compute, cfg, ranges, fid, det,
                                                          lambda rid=rid: state["latest"] != rid)
                    except engine.Cancelled:
                        await ws.send_json(dict(type="superseded", id=rid))
                        break
                    except Exception as e:          # report and keep the socket alive
                        await ws.send_json(dict(type="error", id=rid, detail=str(e)))
                        break
                    if state["latest"] != rid:
                        await ws.send_json(dict(type="superseded", id=rid))
                        break
                    await ws.send_json(dict(type="result", id=rid, fidelity=fid, **payload))
                    done += 1
                # lowest priority, after the full result: the change since the client's last shown
                # result split by stage, then the uncertainty ensemble.  Each starts only after a short
                # idle spell (while the user keeps editing, the next request goes first and these are
                # skipped), and a newer request cancels them like any other superseded work.
                extras = []
                if attr_from is not None:
                    extras.append(("attribution", lambda c, rid=rid, cfg=cfg, a=attr_from, d=det: attribution.attribute(
                        a, cfg, detail_km=(d or {}).get("range_km"), cancel=c)))
                if ens is not None:
                    extras.append(("ensemble", lambda c, cfg=cfg, n=ens: uncertainty.ensemble(cfg, n=n, cancel=c)))
                if not extras or done != len(fidelities) or state["latest"] != rid:
                    continue
                try:
                    await asyncio.wait_for(wake.wait(), BACKGROUND_IDLE_S)
                    continue
                except asyncio.TimeoutError:
                    pass
                for kind, fn in extras:
                    if state["latest"] != rid:
                        break
                    try:
                        out = await asyncio.to_thread(fn, lambda rid=rid: state["latest"] != rid)
                    except engine.Cancelled:
                        break
                    except Exception as e:          # report and keep the socket alive
                        await ws.send_json(dict(type=f"{kind}_error", id=rid, detail=str(e)))
                        continue
                    if state["latest"] == rid:
                        await ws.send_json({"type": kind, "id": rid, kind: engine._jsonable(out)})

        task = asyncio.create_task(worker())
        try:
            while True:
                msg = await ws.receive_text()
                if len(msg) > MAX_BODY_BYTES:
                    await ws.send_json(dict(type="error", id=None, detail="message too large"))
                    continue
                try:
                    data = json.loads(msg)
                    if not isinstance(data, dict):
                        raise ApiError("message must be a JSON object")
                    rid = data.get("id")
                    if not isinstance(rid, (str, int)) or isinstance(rid, bool):
                        raise ApiError("id must be a string or integer")
                    cfg = parse_config(data.get("config"))
                    ranges = parse_ranges(data.get("ranges_km"))
                    fids = data.get("fidelities", ["preview", "full"])
                    if not isinstance(fids, list) or not fids or any(f not in engine.FIDELITIES for f in fids):
                        raise ApiError(f"fidelities must be a non-empty list from {list(engine.FIDELITIES)}")
                    det = parse_detail(data.get("detail"))
                    af = data.get("attribute_from")
                    attr_from = parse_config(af) if af is not None else None
                    if attr_from is not None and (attr_from.detector.kind != "photon" or cfg.detector.kind != "photon"):
                        attr_from = None
                    ens = data.get("ensemble")
                    if ens is not None and (not isinstance(ens, int) or isinstance(ens, bool)
                                            or not 2 <= ens <= uncertainty.MAX_MEMBERS):
                        raise ApiError(f"ensemble must be an integer member count in 2..{uncertainty.MAX_MEMBERS}")
                    if cfg.detector.kind != "photon":
                        ens = None
                except (ApiError, json.JSONDecodeError) as e:
                    await ws.send_json(dict(type="error", id=data.get("id") if isinstance(data, dict) else None,
                                            detail=str(e)))
                    continue
                old = pending.get("req")
                if old is not None:                     # never started: tell the client it was dropped
                    await ws.send_json(dict(type="superseded", id=old[0]))
                state["latest"] = rid
                pending["req"] = (rid, cfg, ranges, fids, det, attr_from, ens)
                wake.set()
        except WebSocketDisconnect:
            pass
        finally:
            state["latest"] = object()                  # cancels whatever is running
            task.cancel()

    attr_lock = asyncio.Semaphore(1)

    @app.post("/api/attribute")
    async def attribute(request: Request):
        body = await _json_body(request)
        old, new = parse_config(body.get("old")), parse_config(body.get("new"))
        det = body.get("detail_km")
        if det is not None and (not isinstance(det, (int, float)) or isinstance(det, bool) or not 0 < det <= 300):
            raise ApiError("detail_km must be in (0, 300] km")
        if old.detector.kind != "photon" or new.detector.kind != "photon":
            raise ApiError("attribution is implemented for photon detectors")
        async with attr_lock:                   # one at a time: it is background work for the UI
            return await asyncio.to_thread(attribution.attribute, old, new, detail_km=det)

    # ------------------------------------------------------------------ sweeps
    @app.post("/api/sweep")
    async def sweep(request: Request):
        body = await _json_body(request)
        cfg = parse_config(body.get("config"))
        param = body.get("parameter")
        values = body.get("values")
        metric = body.get("metric", "range_pd90")
        fidelity = parse_fidelity(body.get("fidelity"))
        if not isinstance(param, str) or not param:
            raise ApiError("parameter must be a config key path such as 'atmosphere.rh_pct'")
        if not isinstance(values, list) or not values or len(values) > MAX_SWEEP_VALUES:
            raise ApiError(f"values must be a list of 1..{MAX_SWEEP_VALUES} values")
        range_km = body.get("range_km")
        if metric in ("range_pd50", "range_pd90"):
            range_km = None
        elif metric in engine.RESULT_KEYS:
            if not isinstance(range_km, (int, float)) or isinstance(range_km, bool) or not 0 < range_km <= 300:
                raise ApiError("range_km in (0, 300] is required for a per-range metric")
        else:
            raise ApiError(f"metric must be range_pd50, range_pd90 or one of {engine.RESULT_KEYS}")
        configs = []
        base = cfg.to_dict()
        for v in values:
            d = json.loads(json.dumps(base))
            _set_path(d, param, v)
            configs.append(parse_config(d))
        try:
            job = jobs.submit(lambda job: _run_sweep(job, configs, param, values, metric, range_km, fidelity))
        except TooManyJobs as e:
            raise HTTPException(429, str(e)) from None
        return dict(job_id=job.id, n=len(values))

    @app.post("/api/sensitivity")
    async def sensitivity_job(request: Request):
        body = await _json_body(request)
        cfg = parse_config(body.get("config"))
        if cfg.detector.kind != "photon":
            raise ApiError("sensitivity is implemented for photon detectors")
        ok = sensitivity.sweepable()
        keys = body.get("keys", list(ok))
        if not isinstance(keys, list) or not keys or len(keys) > sensitivity.MAX_KEYS \
                or any(not isinstance(k, str) or k not in ok for k in keys):
            raise ApiError(f"keys must be 1..{sensitivity.MAX_KEYS} control keys that have a typical range")

        def run(job):
            job.result = dict(curves=[], n=len(keys))      # partial results are readable while it runs
            for i, k in enumerate(keys):
                if job.cancelled:
                    raise engine.Cancelled()
                job.result["curves"].append(sensitivity.sweep_key(cfg, k, ok[k], cancel=lambda: job.cancelled))
                job.progress = (i + 1) / len(keys)
            return job.result
        for old in sens_last:
            old.cancel()
        job = None
        for _ in range(40):                     # the cancelled job stops within one evaluation
            try:
                job = sens_jobs.submit(run)
                break
            except TooManyJobs:
                await asyncio.sleep(0.05)
        if job is None:
            raise HTTPException(429, "a previous sensitivity run is still stopping")
        sens_last[:] = [job]
        return dict(job_id=job.id, n=len(keys))

    @app.get("/api/sweep/{job_id}")
    def sweep_status(job_id: str):
        job = jobs.get(job_id) or sens_jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        return job.to_dict()

    @app.delete("/api/sweep/{job_id}")
    def sweep_cancel(job_id: str):
        job = jobs.get(job_id) or sens_jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        job.cancel()
        return job.to_dict()

    # ------------------------------------------------------------------ export
    async def _export_cfg(request: Request) -> Config:
        if request.method == "GET":
            raw = request.query_params.get("config")
            try:
                data = json.loads(raw) if raw else {}
            except json.JSONDecodeError as e:
                raise ApiError(f"config query parameter is not valid JSON: {e}") from None
        else:
            data = (await _json_body(request)).get("config")
        return parse_config(data)

    @app.get("/api/export/yaml", operation_id="export_yaml_get")
    @app.post("/api/export/yaml", operation_id="export_yaml_post")
    async def export_yaml(request: Request):
        cfg = await _export_cfg(request)
        d = cfg.to_dict(); d.pop("scenarios", None)
        text = f"# irsense config (schema v{control_schema()['version']}, model {irsense.__version__})\n" + \
            yaml.safe_dump(d, sort_keys=False, allow_unicode=True)
        return Response(text, media_type="application/x-yaml",
                        headers={"Content-Disposition": 'attachment; filename="irsense_config.yaml"'})

    @app.get("/api/export/csv", operation_id="export_csv_get")
    @app.post("/api/export/csv", operation_id="export_csv_post")
    async def export_csv(request: Request):
        cfg = await _export_cfg(request)
        res = await asyncio.to_thread(engine.evaluate, cfg)
        buf = io.StringIO()
        prov = provenance(cfg)
        buf.write(f"# irsense {prov['model_version']} config_hash {prov['config_hash']}\n")
        keys = [k for k, v in res.data.items() if np.isfinite(v).any()]
        w = csv.writer(buf)
        w.writerow(["range_km"] + [f"{k} [{engine.RESULT_UNITS.get(k, '')}]" if engine.RESULT_UNITS.get(k) else k
                                   for k in keys])
        for i, R in enumerate(res.range_km):
            w.writerow([f"{R:.4f}"] + [f"{res.data[k][i]:.6g}" for k in keys])
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="irsense_results.csv"'})

    @app.post("/api/import/yaml")
    async def import_yaml(request: Request):
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, f"request body over {MAX_BODY_BYTES} bytes")
        try:
            data = yaml.safe_load(body.decode("utf-8")) or {}
        except (yaml.YAMLError, UnicodeDecodeError) as e:
            raise ApiError(f"not valid YAML: {e}") from None
        if not isinstance(data, dict):
            raise ApiError("YAML config must be a mapping")
        dropped = []
        if data.pop("scenarios", None):
            dropped.append("scenarios")
        cfg = parse_config(data)
        d = cfg.to_dict(); d.pop("scenarios", None)
        return dict(config=d, dropped=dropped)

    # ------------------------------------------------------------------ frontend
    # the Wyrmsight game: same body limit and error format, grading through the IRST compute slots
    from .wyrmsight_api import make_router
    app.include_router(make_router(_json_body, irst_compute, ApiError))

    static = Path(static_dir) if static_dir else _asset_dir(Path(__file__).resolve().parents[2] / "web" / "dist", "dist")
    if (static / "index.html").exists():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=static, html=True), name="static")
    else:
        @app.get("/", response_class=HTMLResponse)
        def index():
            return ("<!doctype html><meta charset=utf-8><title>irsense</title>"
                    "<p>irsense API is running. The web frontend is not built yet; "
                    "the API description is at <a href='/api/openapi.json'>/api/openapi.json</a>.</p>")

    return app


def _set_path(d: dict, path: str, value) -> None:
    keys = path.split(".")
    cur = d
    for k in keys[:-1]:
        if not isinstance(cur.get(k), dict):
            raise ApiError(f"unknown parameter {path!r}")
        cur = cur[k]
    if keys[-1] not in cur:
        raise ApiError(f"unknown parameter {path!r}")
    cur[keys[-1]] = value


def _run_sweep(job, configs, param, values, metric, range_km, fidelity) -> dict:
    rows = []
    for i, (c, v) in enumerate(zip(configs, values)):
        if job.cancelled:
            raise engine.Cancelled()
        if range_km is None:
            res = engine.evaluate(c, fidelity=fidelity, cancel=lambda: job.cancelled)
            h = engine.headline(res)[metric]
            rows.append(dict(value=v, metric=h["value_km"], status=h["status"]))
        else:
            res = engine.evaluate(c, [float(range_km)], fidelity="full", cancel=lambda: job.cancelled)
            x = float(res.data[metric][0])
            rows.append(dict(value=v, metric=x if np.isfinite(x) else None, status="ok"))
        job.progress = (i + 1) / len(configs)
    unit = "km" if range_km is None else engine.RESULT_UNITS.get(metric, "")
    return dict(parameter=param, metric=metric, unit=unit, range_km=range_km, rows=rows)


app = None


def get_app() -> FastAPI:
    """Module-level app for ``uvicorn irsense_server.app:get_app --factory``."""
    global app
    if app is None:
        app = create_app()
    return app
