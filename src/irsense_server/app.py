"""HTTP + WebSocket API over the irsense engine.

Endpoints (all JSON unless noted)::

    GET  /api/health
    GET  /api/schema                    control schema generated from irsense.config
    GET  /api/presets                   illustrative example configurations (and their scenarios)
    POST /api/evaluate                  {config, ranges_km?, fidelity?} -> result + provenance
    WS   /api/stream                    {id, config, ranges_km?} -> preview result, then full result;
                                        a newer request on the same socket cancels the older one
    POST /api/sweep                     {config, parameter, values, metric, range_km?, fidelity?} -> {job_id}
    GET  /api/sweep/{job_id}            progress and, when done, the sweep result
    DELETE /api/sweep/{job_id}          cancel a running sweep
    GET|POST /api/export/{csv|yaml}     config in (query parameter ``config`` as JSON, or JSON body) -> file

Every request is validated by :meth:`irsense.config.Config.validate`, the same validation the CLI
uses, plus API limits (no server-side file paths, capped range points and sweep sizes).
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response

import irsense
from irsense import cache, engine
from irsense.config import Config, control_schema
from irsense.provenance import provenance

from .jobs import JobManager, TooManyJobs

MAX_RANGES = 400
MAX_SWEEP_VALUES = 64
MAX_BODY_BYTES = 1_000_000
MAX_CONCURRENT_JOBS = 2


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


def result_payload(cfg: Config, res) -> dict:
    return dict(result=engine.results_to_dict(res), provenance=provenance(cfg))


# ============================================================================ presets
def presets_dir() -> Path:
    env = os.environ.get("IRSENSE_PRESETS_DIR")
    if env:
        return Path(env)
    return Path(irsense.__file__).resolve().parents[2] / "configs"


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


# ============================================================================ app
def create_app(static_dir: str | Path | None = None) -> FastAPI:
    # docs_url/redoc_url off: FastAPI's doc pages load Swagger/ReDoc from a CDN, which breaks offline use
    app = FastAPI(title="irsense", version=irsense.__version__, docs_url=None, redoc_url=None,
                  openapi_url="/api/openapi.json")
    jobs = JobManager(max_running=MAX_CONCURRENT_JOBS)
    app.state.jobs = jobs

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

    @app.get("/api/presets")
    def presets():
        return dict(presets=load_presets())

    # ------------------------------------------------------------------ evaluation
    @app.post("/api/evaluate")
    async def evaluate(request: Request):
        body = await _json_body(request)
        cfg = parse_config(body.get("config"))
        ranges = parse_ranges(body.get("ranges_km"))
        fidelity = parse_fidelity(body.get("fidelity"))
        res = await asyncio.to_thread(engine.evaluate, cfg, ranges, fidelity=fidelity)
        return result_payload(cfg, res)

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
                rid, cfg, ranges, fidelities = req
                for fid in fidelities:
                    if state["latest"] != rid:
                        break
                    try:
                        res = await asyncio.to_thread(engine.evaluate, cfg, ranges, fidelity=fid,
                                                      cancel=lambda rid=rid: state["latest"] != rid)
                    except engine.Cancelled:
                        await ws.send_json(dict(type="superseded", id=rid))
                        break
                    except Exception as e:          # report and keep the socket alive
                        await ws.send_json(dict(type="error", id=rid, detail=str(e)))
                        break
                    if state["latest"] != rid:
                        await ws.send_json(dict(type="superseded", id=rid))
                        break
                    await ws.send_json(dict(type="result", id=rid, fidelity=fid, **result_payload(cfg, res)))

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
                except (ApiError, json.JSONDecodeError) as e:
                    await ws.send_json(dict(type="error", id=data.get("id") if isinstance(data, dict) else None,
                                            detail=str(e)))
                    continue
                old = pending.get("req")
                if old is not None:                     # never started: tell the client it was dropped
                    await ws.send_json(dict(type="superseded", id=old[0]))
                state["latest"] = rid
                pending["req"] = (rid, cfg, ranges, fids)
                wake.set()
        except WebSocketDisconnect:
            pass
        finally:
            state["latest"] = object()                  # cancels whatever is running
            task.cancel()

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

    @app.get("/api/sweep/{job_id}")
    def sweep_status(job_id: str):
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        return job.to_dict()

    @app.delete("/api/sweep/{job_id}")
    def sweep_cancel(job_id: str):
        job = jobs.get(job_id)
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

    # ------------------------------------------------------------------ frontend
    static = Path(static_dir) if static_dir else Path(__file__).resolve().parents[2] / "web" / "dist"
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
