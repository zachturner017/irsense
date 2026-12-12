"""Generic UAV-class presets: valid, inside the validated envelope, labelled, and sensible across aspect."""
from pathlib import Path

import numpy as np
import pytest

from irsense import engine, validity
from irsense.config import Config

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
FILES = sorted(CONFIGS.glob("uav_class_*.yaml"))


def test_three_classes_exist():
    assert [f.stem for f in FILES] == ["uav_class_large", "uav_class_medium", "uav_class_small"]


@pytest.mark.parametrize("f", FILES, ids=lambda f: f.stem)
def test_labelled_generic_and_illustrative(f):
    text = f.read_text()
    assert "GENERIC" in text.splitlines()[0] and "ILLUSTRATIVE" in text.splitlines()[0]
    assert "Assumed" in text and "not any specific aircraft" in text
    assert Config.from_yaml(f).name.startswith("Generic")


@pytest.mark.parametrize("f", FILES, ids=lambda f: f.stem)
def test_valid_inside_envelope_and_pd_falls_across_the_sweep(f):
    base = Config.from_yaml(f)
    for sc_ in [{}] + [s for s in base.scenarios]:
        s = {k: v for k, v in sc_.items() if k != "name"}
        cfg = base.with_overrides(s)
        notes = validity.check(cfg)
        if cfg.scene.target.altitude_agl_m > 0:           # airborne: amber notices are expected and must say why
            assert any("airborne" in n["module"] for n in notes)
            assert all(("airborne" in n["module"]) or ("path amounts" in n["module"]) for n in notes), notes
        else:
            assert notes == [], (f.stem, sc_.get("name"))
        r = engine.evaluate(cfg)
        pd = np.asarray(r["pd"])
        assert np.all(np.isfinite(pd)) and pd[0] > 0.9
    nose = engine.evaluate(base.with_overrides({"scene": {"target": {"aspect_deg": 0}}}))
    assert nose["pd"][-1] < 0.5                     # nose-on, the smallest silhouette, is lost within the sweep


def test_medium_class_has_airborne_scenarios_with_ground_and_sky_backgrounds():
    base = Config.from_yaml(CONFIGS / "uav_class_medium.yaml")
    names = [s["name"] for s in base.scenarios]
    kinds = {}
    for sc_ in base.scenarios:
        if "airborne" in sc_["name"]:
            cfg = base.with_overrides({k: v for k, v in sc_.items() if k != "name"})
            r = engine.evaluate(cfg)
            dep = float(r["depression_deg"][np.isfinite(r["depression_deg"])][0])
            kinds[sc_["name"]] = engine.background_kind(cfg, dep)
    assert sorted(kinds.values()) == ["ground", "sky"], (names, kinds)


@pytest.mark.parametrize("name", ["medium", "large"])
def test_exhaust_patch_adds_signal_only_when_seen_from_behind(name):
    base = Config.from_yaml(CONFIGS / f"uav_class_{name}.yaml")
    rng = np.array([10.0, 20.0])
    def dl(aspect, area):
        c = base.with_overrides({"scene": {"target": {"aspect_deg": aspect, "hotspot_area_m2": area}}})
        return engine.evaluate(c, rng)["dL_app"]
    assert np.all(dl(180, base.scene.target.hotspot_area_m2) > dl(180, 0.0))
    np.testing.assert_allclose(dl(0, base.scene.target.hotspot_area_m2), dl(0, 0.0))
