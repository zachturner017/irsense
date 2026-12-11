"""The plot explainers must point at real config keys and real functions."""
import importlib

import pytest

from irsense import explain
from irsense.config import control_schema

PLOTS = ["pd", "budget", "spectra", "diurnal", "mtf", "noise", "image"]


def _schema_keys():
    keys = set()

    def walk(n):
        if isinstance(n, dict):
            if "key" in n and "type" in n:
                keys.add(n["key"])
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(control_schema()["controls"])
    return keys


def _resolve(ref: str):
    parts = ref.split(".")
    for i in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module(".".join(parts[:i]))
        except ImportError:
            continue
        for a in parts[i:]:
            obj = getattr(obj, a)
        return obj
    raise ImportError(ref)


def test_every_web_plot_has_an_explainer():
    assert set(explain.EXPLAINERS) == set(PLOTS)


@pytest.mark.parametrize("plot", PLOTS)
def test_explainer_references_exist(plot):
    e = explain.EXPLAINERS[plot]
    keys = _schema_keys()
    assert e["equations"] and e["summary"] and e["title"]
    for k in e["keys"]:
        assert k in keys, k
    for f in e["functions"]:
        assert callable(_resolve(f)) or isinstance(_resolve(f), property), f
    for c in e["confidence"]:
        assert c in explain.CONFIDENCE
    for eq in e["equations"]:
        assert eq["tex"].strip() and eq["note"].strip()
        assert eq["tex"].count("{") == eq["tex"].count("}"), eq["tex"]


def test_confidence_numbers_come_from_the_validation_run():
    from irsense.validation import run_validation
    v = run_validation()
    c = explain.confidence()["transmittance"]["text"]
    assert f"{v['bands']['MWIR 3-5 um']['rms']:.3f}" in c
    assert f"{v['bands']['LWIR 8-12 um']['rms']:.3f}" in c
    assert str(v["n_cases"]) in c
    assert "{" not in c
