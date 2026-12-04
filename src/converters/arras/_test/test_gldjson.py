"""Tests of `converters.arras.gldjson`"""

import json

import pytest

from arras.model import Model, ModelError, FSO_MINIMAL

import converters.arras.glm as glm
import converters.arras.gldjson as gldjson

MODEL = """
class meter {
    double power[kW];
    double voltage[V];
}
object meter:3 {
    name "m1";
    power 1.5 MW;
}
object meter {
    parent "m1";
}
"""

def _model() -> Model:
    m = Model()
    glm.read(m, MODEL)
    return m

def test_sections():
    data = gldjson.to_json(_model())
    assert data["application"] == "gridlabd"
    for key in ("version", "modules", "header", "classes", "globals", "schedules", "objects"):
        assert key in data
    assert "filters" not in data
    assert data["objects"]["m1"] == {"id": "3", "class": "meter", "power": "1500.0 kW", "voltage": "0.0"}
    assert data["objects"]["meter:4"]["parent"] == "m1"

def test_minimal_leaves_out_defaults():
    m = _model()
    m.globals.set("filesave_options", str(m.globals.find("filesave_options").value | FSO_MINIMAL))
    assert "voltage" not in gldjson.to_json(m)["objects"]["m1"]

def test_round_trip(tmp_path):
    m = _model()
    path = tmp_path / "model.json"
    text = gldjson.write(m, str(path))
    assert path.read_text(encoding="utf-8") == text
    for source in (str(path), text, json.loads(text)):
        n = Model()
        gldjson.read(n, source)
        assert list(n.objects) == ["m1", "meter:4"]
        assert n.get_property("meter:4", "parent") == "m1"
        assert n.get_property("m1", "power") == "1500.0 kW"

def test_same_as_arras_model():
    m = _model()
    assert gldjson.to_json(m) == m.to_json()
    assert gldjson.write(m, indent=2) == m.write_json(indent=2)

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="not from gridlabd"):
        gldjson.read(Model(), {"objects": {}})
    with pytest.raises(ModelError, match="unable to read JSON"):
        gldjson.read(Model(), str(tmp_path / "missing.json"))
    with pytest.raises(ModelError, match="unable to read JSON"):
        gldjson.read(Model(), "{not json")
