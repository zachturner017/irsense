"""HTTP and WebSocket API (irsense_server)."""
import json
import re
import time

import numpy as np
from irsense.atmosphere import DATA_DIR
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from irsense import engine  # noqa: E402
from irsense.config import Config  # noqa: E402
from irsense_server import create_app  # noqa: E402
from irsense_server.app import MAX_RANGES  # noqa: E402

SMALL = {"platform": {"ranges": {"start_km": 4.0, "stop_km": 20.0, "num": 6}}}


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def test_schema_and_presets(client):
    s = client.get("/api/schema").json()
    assert s["version"] >= 1 and len(s["controls"]) > 50
    presets = client.get("/api/presets").json()["presets"]
    ids = {p["id"] for p in presets}
    assert {"mwir_uav_baseline", "lwir_microbolometer", "mwir_uav_baseline:humid-hazy"} <= ids
    assert all(p["illustrative"] for p in presets)
    for p in presets:                                   # every preset is a valid API config
        assert client.post("/api/evaluate", json={"config": p["config"], "ranges_km": [5.0]}).status_code == 200


def test_evaluate_matches_engine_and_has_provenance(client):
    r = client.post("/api/evaluate", json={"config": SMALL})
    assert r.status_code == 200
    body = r.json()
    direct = engine.evaluate(Config.from_dict(SMALL))
    got = np.array([np.nan if v is None else v for v in body["result"]["data"]["snr"]])
    np.testing.assert_array_equal(got, direct["snr"])
    prov = body["provenance"]
    assert prov["model_version"] and set(prov["data_files"]) == {f.name for f in DATA_DIR.glob("*.npz")} and len(prov["config_hash"]) == 32
    assert set(body["result"]["headline"]) == {"range_pd50", "range_pd90"}
    assert body["result"]["units"]["sigma"] == "e⁻"


def test_evaluate_rejects_bad_input(client):
    cases = [
        {"config": {"atmosphere": {"rh_pct": 140}}},
        {"config": {"atmosphere": {"humidity": 40}}},
        {"config": {"scene": {"materials": {"x": {"csv": "/etc/passwd"}}}}},
        {"config": {"scenarios": [{"name": "a"}]}},
        {"config": SMALL, "ranges_km": [5.0, 4.0]},
        {"config": SMALL, "ranges_km": list(np.linspace(1, 20, MAX_RANGES + 1))},
        {"config": SMALL, "fidelity": "ultra"},
        {"config": "not an object"},
    ]
    for body in cases:
        r = client.post("/api/evaluate", json=body)
        assert r.status_code == 422, body
        assert r.json()["detail"]
    assert client.post("/api/evaluate", content=b"{nope", headers={"content-type": "application/json"}).status_code == 422
    big = json.dumps({"config": {"name": "x" * 1_100_000}})
    assert client.post("/api/evaluate", content=big, headers={"content-type": "application/json"}).status_code == 413


def test_stream_sends_preview_then_full_and_supersedes(client):
    with client.websocket_connect("/api/stream") as ws:
        ws.send_json({"id": "a", "config": SMALL})
        ws.send_json({"id": "b", "config": {**SMALL, "atmosphere": {"visibility_km": 9.0}}})
        seen = []
        while True:
            m = ws.receive_json()
            seen.append((m["type"], m["id"], m.get("fidelity")))
            if m["type"] == "result" and m["id"] == "b" and m["fidelity"] == "full":
                break
        assert ("result", "b", "preview") in seen
        assert seen.index(("result", "b", "preview")) < seen.index(("result", "b", "full"))
        # "a" was dropped (superseded) or finished before "b" arrived; it never follows "b"
        assert all(s[1] == "b" for s in seen[seen.index(("result", "b", "preview")):])
        ws.send_json({"id": 3, "config": {"atmosphere": {"rh_pct": 400}}})
        m = ws.receive_json()
        assert m["type"] == "error" and m["id"] == 3 and "rh_pct" in m["detail"]
        ws.send_json({"id": 4, "config": SMALL, "fidelities": ["full"]})
        m = ws.receive_json()
        assert m["type"] == "result" and m["fidelity"] == "full" and m["result"]["meta"]["fidelity"] == "full"


def _wait(client, job_id, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = client.get(f"/api/sweep/{job_id}").json()
        if s["status"] not in ("queued", "running"):
            return s
        time.sleep(0.05)
    raise AssertionError("sweep did not finish")


def test_sweep_job_progress_and_result(client):
    r = client.post("/api/sweep", json={"config": SMALL, "parameter": "atmosphere.visibility_km",
                                        "values": [5.0, 20.0], "metric": "snr", "range_km": 10.0})
    assert r.status_code == 200
    s = _wait(client, r.json()["job_id"])
    assert s["status"] == "done" and s["progress"] == 1.0
    rows = s["result"]["rows"]
    assert rows[0]["metric"] < rows[1]["metric"]                # clearer air, more SNR
    r = client.post("/api/sweep", json={"config": SMALL, "parameter": "detector.read_noise_e",
                                        "values": [20.0, 400.0], "metric": "range_pd90"})
    s = _wait(client, r.json()["job_id"])
    assert s["status"] == "done" and s["result"]["unit"] == "km"
    bad = [{"config": SMALL, "parameter": "atmosphere.nope", "values": [1], "metric": "snr", "range_km": 5},
           {"config": SMALL, "parameter": "atmosphere.rh_pct", "values": [500], "metric": "snr", "range_km": 5},
           {"config": SMALL, "parameter": "atmosphere.rh_pct", "values": [50], "metric": "snr"},
           {"config": SMALL, "parameter": "atmosphere.rh_pct", "values": list(range(65)), "metric": "range_pd90"}]
    for b in bad:
        assert client.post("/api/sweep", json=b).status_code == 422, b
    assert client.get("/api/sweep/nope").status_code == 404


def test_sweep_concurrency_cap_and_cancel():
    client = TestClient(create_app())
    body = {"config": SMALL, "parameter": "site.lat_deg", "values": list(np.linspace(0, 60, 40)), "metric": "range_pd90"}
    ids = [client.post("/api/sweep", json=body).json()["job_id"] for _ in range(2)]
    assert client.post("/api/sweep", json=body).status_code == 429
    for i in ids:
        assert client.delete(f"/api/sweep/{i}").status_code == 200
    assert {_wait(client, i)["status"] for i in ids} <= {"cancelled", "done"}


_REMOTE_LOAD = re.compile(r"""(?:\b(?:src|href|action)\s*=\s*["']?|url\(\s*["']?|@import\s+["']?)(?:https?:)?//""", re.I)


def test_no_cdn_pages(client):
    """Nothing served at / loads from another host (the e2e suite checks this with the network blocked)."""
    assert client.get("/api/docs").status_code == 404 and client.get("/api/redoc").status_code == 404
    index = client.get("/").text
    assert not _REMOTE_LOAD.search(index)
    for asset in re.findall(r"""(?:src|href)=["'](?:\./)?(assets/[^"']+\.(?:css|js))""", index):
        body = client.get("/" + asset)
        assert body.status_code == 200
        if asset.endswith(".css"):
            assert not _REMOTE_LOAD.search(body.text), asset
    assert client.get("/api/openapi.json").status_code == 200


def test_no_telemetry_exporter_installed():
    """FastAPI depends on opentelemetry-api, a no-op without an SDK and exporter; keep those absent."""
    import importlib.util
    for mod in ("opentelemetry.sdk", "opentelemetry.exporter"):
        try:
            assert importlib.util.find_spec(mod) is None, f"{mod} is installed: it could send telemetry"
        except ModuleNotFoundError:
            pass


def test_export_yaml_round_trips_and_csv(client):
    cfg = {"site": {"local_hour": 9.5}, "atmosphere": {"rh_pct": 70.0}}
    y = client.get("/api/export/yaml", params={"config": json.dumps(cfg)})
    assert y.status_code == 200
    import yaml
    back = Config.from_dict(yaml.safe_load(y.text))
    assert back.site.local_hour == 9.5 and back.atmosphere.rh_pct == 70.0
    c = client.post("/api/export/csv", json={"config": SMALL})
    lines = c.text.strip().splitlines()
    assert lines[0].startswith("# irsense") and lines[1].startswith("range_km,") and len(lines) == 2 + 6
    assert client.get("/api/export/csv", params={"config": "{bad"}).status_code == 422


def test_evaluate_with_detail_and_diurnal(client):
    r = client.post("/api/evaluate", json={"config": SMALL, "fidelity": "preview", "detail": {"range_km": 9.0, "seed": 2}})
    assert r.status_code == 200
    body = r.json()
    d = body["detail"]
    assert d["valid"] and d["range_km"] == 9.0
    assert set(d) >= {"spectra", "budget", "mtf", "ensquared", "image"}
    im = d["image"]
    assert len(im["pixels"]) == im["shape"][0] <= 128 and "mean" not in im and im["seed"] == 2
    assert len(body["diurnal"]["hours"]) == 97
    assert body["result"]["meta"]["threshold_sigma"] > 0
    assert body["result"]["meta"]["fidelity"] == "preview"
    # bad detail requests are refused
    for bad in ({"range_km": -1}, {"seed": -2}, {"range_km": 5, "extra": 1}, {"seed": True}):
        assert client.post("/api/evaluate", json={"config": SMALL, "detail": bad}).status_code == 422


def test_preview_detail_does_not_force_full_thermal_spin_up():
    """A preview's detail and diurnal plots reuse the preview thermal state (relaxed spin-up)."""
    from irsense import cache
    from irsense.config import Config
    from irsense_server.app import compute
    cache.clear_all()
    cfg = Config.from_dict({**SMALL, "site": {"day_of_year": 77}})
    out = compute(cfg, None, "preview", {"range_km": None, "seed": 1})
    assert out["result"]["meta"]["thermal_relaxed"] is True
    # only the relaxed (preview) background state is in the cache: no full spin-up was run
    assert cache.stats()["thermal_background"]["size"] == 1


def test_import_yaml(client):
    text = "name: t\nsite:\n  local_hour: 7.5\nscenarios:\n  - name: a\n    site: {local_hour: 9}\n"
    r = client.post("/api/import/yaml", content=text.encode())
    assert r.status_code == 200
    assert r.json()["config"]["site"]["local_hour"] == 7.5 and r.json()["dropped"] == ["scenarios"]
    assert client.post("/api/import/yaml", content=b"- just\n- a list\n").status_code == 422
    assert client.post("/api/import/yaml", content=b"site: {local_hour: 99}\n").status_code == 422
    assert client.post("/api/import/yaml", content=b"a: [unclosed\n").status_code == 422


def test_explain_and_validity(client):
    e = client.get("/api/explain").json()
    assert set(e["plots"]) == {"pd", "budget", "spectra", "diurnal", "mtf", "noise", "image", "geometry"}
    assert e["validation"]["n_cases"] > 100 and "{" not in e["confidence"]["transmittance"]["text"]
    ok = client.post("/api/evaluate", json={"config": SMALL, "ranges_km": [5.0]}).json()
    assert ok["validity"] == []
    wfe = {**SMALL, "optics": {"wfe_rms_waves_at_band_center": 0.3}}
    notes = client.post("/api/evaluate", json={"config": wfe, "ranges_km": [5.0]}).json()["validity"]
    assert notes and notes[0]["keys"] == ["optics.wfe_rms_waves_at_band_center"] and notes[0]["level"] == "amber"


def test_attribute_endpoint(client):
    new = {**SMALL, "processing": {"pfa_per_pixel": 1e-8}}
    a = client.post("/api/attribute", json={"old": SMALL, "new": new}).json()
    assert a["separable"] and [s["stage"] for s in a["stages"] if s["changed"]] == ["threshold"]
    assert client.post("/api/attribute", json={"old": SMALL, "new": new, "detail_km": -1}).status_code == 422
    assert client.post("/api/attribute", json={"old": SMALL, "new": {"detector": {"kind": "thermal"}}}).status_code == 422


def test_stream_attribution_after_full_and_cancelled_by_newer_request(client):
    new = {**SMALL, "processing": {"pfa_per_pixel": 1e-8}}
    with client.websocket_connect("/api/stream") as ws:
        ws.send_json({"id": 1, "config": new, "attribute_from": SMALL})
        types = []
        while True:
            m = ws.receive_json()
            types.append((m["type"], m.get("fidelity")))
            if m["type"] == "attribution":
                break
        assert types[-3:] == [("result", "preview"), ("result", "full"), ("attribution", None)]
        a = m["attribution"]
        assert [s["stage"] for s in a["stages"] if s["changed"]] == ["threshold"]
        # a newer request right after the full result: no attribution for the old one ever arrives
        ws.send_json({"id": 2, "config": SMALL, "attribute_from": new})
        ws.send_json({"id": 3, "config": SMALL, "fidelities": ["preview"]})
        seen = []
        while True:
            m = ws.receive_json()
            seen.append((m["type"], m["id"]))
            if m["type"] == "result" and m["id"] == 3:
                break
        assert ("attribution", 2) not in seen


def test_stream_ensemble(client):
    with client.websocket_connect("/api/stream") as ws:
        ws.send_json({"id": 1, "config": SMALL, "ensemble": 4})
        while True:
            m = ws.receive_json()
            if m["type"] == "ensemble":
                break
            assert m["type"] == "result"
        e = m["ensemble"]
        assert e["n"] == 4 and len(e["pd_min"]) == len(e["range_km"]) == 6
        ws.send_json({"id": 2, "config": SMALL, "ensemble": 99})
        m = ws.receive_json()
        assert m["type"] == "error" and "ensemble" in m["detail"]


def test_guided_scenarios_endpoint(client):
    g = client.get("/api/guided").json()["scenarios"]
    assert 5 <= len(g) <= 8 and all("expect" not in s for s in g)
    from irsense.guided import merge
    for s in g:                                          # every step is a valid API config
        cfg = merge(s["base"], s["steps"][-1]["overrides"])
        assert client.post("/api/evaluate", json={"config": cfg, "ranges_km": [5.0]}).status_code == 200


def test_sensitivity_job(client):
    keys = ["optics.aperture_diameter_m", "atmosphere.visibility_km"]
    j = client.post("/api/sensitivity", json={"config": SMALL, "keys": keys}).json()
    s = _wait(client, j["job_id"], timeout=120)
    assert s["status"] == "done" and [c["key"] for c in s["result"]["curves"]] == keys
    assert all(c["points"] for c in s["result"]["curves"])
    assert client.post("/api/sensitivity", json={"config": SMALL, "keys": ["name"]}).status_code == 422
    assert client.post("/api/sensitivity", json={"config": SMALL, "keys": []}).status_code == 422


def test_two_concurrent_streams_are_independent(client):
    """The A/B view opens one stream per configuration; each must answer only for its own requests."""
    a_cfg = SMALL
    b_cfg = {**SMALL, "optics": {"aperture_diameter_m": 0.01}}
    with client.websocket_connect("/api/stream") as wa, client.websocket_connect("/api/stream") as wb:
        wa.send_json({"id": "a", "config": a_cfg, "fidelities": ["full"]})
        wb.send_json({"id": "b", "config": b_cfg, "fidelities": ["full"]})
        ma, mb = wa.receive_json(), wb.receive_json()
        assert (ma["type"], ma["id"]) == ("result", "a") and (mb["type"], mb["id"]) == ("result", "b")
        # same config on both sides gives identical results; different configs do not
        wb.send_json({"id": "b2", "config": a_cfg, "fidelities": ["full"]})
        mb2 = wb.receive_json()
        assert mb2["result"]["data"]["pd"] == ma["result"]["data"]["pd"]
        assert mb["result"]["data"]["pd"] != ma["result"]["data"]["pd"]


def test_asset_dir_falls_back_to_the_bundled_copy(tmp_path):
    from irsense_server.app import _asset_dir
    assert _asset_dir(tmp_path, "configs") == tmp_path
    missing = tmp_path / "nope"
    got = _asset_dir(missing, "configs")
    assert got.parts[-2:] == ("_bundle", "configs")


def test_irst_rejects_too_many_ranges_and_queue_overflow_gives_429():
    import asyncio
    from fastapi.testclient import TestClient
    from irsense_server import app as appmod
    c = TestClient(appmod.create_app())
    r = c.post("/api/irst/evaluate", json={"config": {}, "ranges_km": [10.0 + i for i in range(appmod.IRST_MAX_RANGES + 1)]})
    assert r.status_code == 422 and "at most" in r.json()["detail"]


def test_irst_queue_overflow_gives_429(monkeypatch):
    import asyncio
    import threading
    import httpx
    from irsense_server import app as appmod
    gate = threading.Event()
    monkeypatch.setattr(appmod.irst, "evaluate", lambda cfg, ranges=None, detail_range_km=None: (gate.wait(20), dict(ranges_km=[1.0]))[1])
    monkeypatch.setattr(appmod, "provenance", lambda cfg: {})
    app = appmod.create_app()

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as cl:
            tasks = [asyncio.create_task(cl.post("/api/irst/evaluate", json={"config": {}})) for _ in range(appmod.IRST_MAX_QUEUED + 6)]
            await asyncio.sleep(1.0)
            gate.set()
            return [r.status_code for r in await asyncio.gather(*tasks)]

    codes = asyncio.run(go())
    assert codes.count(429) >= 1 and codes.count(200) >= 2, codes
