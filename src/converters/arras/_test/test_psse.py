"""Tests of `converters.arras.psse` (need `module pypower`)"""

import os

import pytest

from arras.model import Model, ModelError

import converters.arras.psse as psse
import converters.arras.ppcase as ppcase
import converters.arras.glm as glm

DATA = os.path.join(os.path.dirname(__file__), "data")

@pytest.mark.usefixtures("pypower")
def test_ieee14():
    m = Model()
    notes = psse.read(m, os.path.join(DATA, "IEEE_14_bus.raw"))
    assert notes[0] == "PSS/E revision 33"
    names = list(m.objects)
    assert sum(1 for x in names if x.startswith("pp_bus_")) == 14
    assert sum(1 for x in names if x.startswith("pp_gen_")) == 5
    assert sum(1 for x in names if x.startswith("pp_branch_")) == 20
    assert not any(x.startswith("pp_gencost_") for x in names)
    assert m.get_property("pp_bus_1", "type") == "REF"
    assert m.globals.get("pypower::baseMVA") == "+100 MVA"

@pytest.mark.usefixtures("pypower")
def test_revision35_text():
    with open(os.path.join(DATA, "psse_v35.raw"), encoding="utf-8") as fh:
        text = fh.read()
    m = Model()
    notes = psse.read(m, text)
    assert notes[0] == "PSS/E revision 35"
    assert any("switching device" in x for x in notes)
    assert sum(1 for x in m.objects if x.startswith("pp_bus_")) == 3
    # the model writes as GLM and PY and reads back the same
    n = Model()
    glm.read(n, glm.write(m))
    assert ppcase.write(n) == ppcase.write(m)

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="invalid PSS/E RAW file"):
        psse.read(Model(), "not a raw file\nat all\n")
    with pytest.raises(ModelError, match="unable to read"):
        psse.read(Model(), str(tmp_path / "missing.raw"))
