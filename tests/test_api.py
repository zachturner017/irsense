"""HTTP and WebSocket API (irsense_server)."""
import json
import time

import numpy as np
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
    assert prov["model_version"] and len(prov["data_files"]) == 3 and len(prov["config_hash"]) == 32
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


def test_no_cdn_pages(client):
    assert client.get("/api/docs").status_code == 404 and client.get("/api/redoc").status_code == 404
    assert "http" not in client.get("/").text.replace("/api/openapi.json", "")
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
