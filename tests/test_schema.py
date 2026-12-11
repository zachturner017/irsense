"""The control schema is generated from config.py and drives validation for the CLI and the API."""
import json

import pytest

from irsense import cli
from irsense.config import GROUPS, Config, control_schema

SCHEMA = control_schema()
CONTROLS = SCHEMA["controls"]
GROUP_IDS = {g["id"] for g in GROUPS}


def _override(path, value):
    out = cur = {}
    keys = path.split(".")
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value
    return out


def test_schema_is_json_and_covers_every_leaf_key():
    json.dumps(SCHEMA, allow_nan=False)
    keys = [c["key"] for c in CONTROLS]
    assert len(keys) == len(set(keys))
    flat = []

    def walk(d, prefix=""):
        for k, v in d.items():
            p = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict) and p not in ("scene.materials",):
                walk(v, p)
            else:
                flat.append(p)
    walk(Config().to_dict())
    assert sorted(flat) == sorted(keys)


@pytest.mark.parametrize("c", CONTROLS, ids=lambda c: c["key"])
def test_control_metadata_complete(c):
    assert c["group"] in GROUP_IDS and c["help"] and c["label"]
    for k in ("type", "unit", "min", "max", "step", "default", "typical", "valid"):
        assert k in c
    if c["type"] in ("float", "int", "float_or_choice") and c["key"] not in ("name",):
        assert c["min"] is not None and c["max"] is not None, "numeric controls need hard limits"
    if c["typical"] is not None:
        lo, hi = c["typical"]
        assert c["min"] <= lo < hi <= c["max"]
    if c["type"] == "enum":
        assert c["default"] in c["choices"]


@pytest.mark.parametrize("c", [c for c in CONTROLS if c["control"] and c["type"] in ("float", "int", "float_or_choice")],
                         ids=lambda c: c["key"])
def test_each_numeric_control_edits_one_key_and_enforces_limits(c):
    # the default round-trips through the same validation the CLI and API use
    cfg = Config.from_dict(_override(c["key"], c["default"] if c["default"] is not None else c["typical"][0]))
    assert cfg.to_dict() is not None
    # one step past each hard limit is rejected
    span = c["max"] - c["min"]
    for bad in (c["min"] - 0.01 * span - (1 if c["type"] == "int" else 0), c["max"] + 0.01 * span + (1 if c["type"] == "int" else 0)):
        if c["type"] == "int":
            bad = int(round(bad))
        with pytest.raises(ValueError):
            Config.from_dict(_override(c["key"], bad))
    if c["exclusive_min"]:
        with pytest.raises(ValueError):
            Config.from_dict(_override(c["key"], c["min"]))


def test_type_errors_are_rejected():
    for bad in [{"atmosphere": {"rh_pct": "humid"}}, {"platform": {"ranges": {"num": 3.5}}},
                {"processing": {"ttp_enabled": 1}}, {"detector": {"format_px": [640, 0]}},
                {"detector": {"integration_time_ms": "fast"}}, {"scene": {"background": "lava"}},
                {"atmosphere": {"cloud_layers": [{"base_m": 900, "top_m": 800}]}}]:
        with pytest.raises(ValueError):
            Config.from_dict(bad)


def test_example_configs_still_validate():
    from pathlib import Path
    for p in (Path(__file__).parents[1] / "configs").glob("*.yaml"):
        Config.from_yaml(p)


def test_cli_schema_matches(capsys):
    cli.main(["schema"])
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(SCHEMA))
