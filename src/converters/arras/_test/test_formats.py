"""Tests of `converters.arras` (format selection) and of the docstring examples"""

import os
import doctest

import pytest

from arras.model import Model, ModelError

import converters.arras as ca

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
DATA = os.path.join(os.path.dirname(__file__), "data")

def test_format_of():
    assert ca.format_of("a.glm") == "glm"
    assert ca.format_of("A.JSON") == "json"
    assert ca.format_of("case.raw") == "raw"
    assert ca.format_of("CASE.EPC") == "epc"
    assert ca.format_of("case.aux") == "aux"
    assert ca.format_of("case14.py") == "py"
    assert ca.format_of("case14.m") == "matpower"
    assert ca.format_of("grid.xiidm") == "xiidm"
    assert ca.format_of("IEEE14.jobs") == "dynawo"
    assert ca.format_of("grid.DGS") == "dgs"
    assert ca.format_of("LF.xlsx") == "etap"
    assert ca.format_of("forecast.csv") == "openstef"
    assert ca.format_of("case_EQ.xml") == "cim"
    assert ca.format_of("feeder.mdb") == "mdb"
    assert ca.format_of("feeder.dew") == "dew"
    assert ca.format_of("https://example.com/path/model.glm?raw=true") == "glm"
    with pytest.raises(ModelError, match="file type '.tsv' is not supported"):
        ca.format_of("data.tsv")

def test_read_write(tmp_path):
    m = Model()
    ca.glm.read(m, "class item { double x[m]; }\nobject item { name a; x 2 m; }\n")
    for name in ("a.glm", "a.json"):
        path = str(tmp_path / name)
        assert ca.write(m, path) == open(path, encoding="utf-8").read()
        n = Model()
        assert ca.read(n, path) is None
        assert n.get_property("a", "x") == "2 m"
    path = str(tmp_path / "a.txt")
    ca.write(m, path, format="glm")
    n = Model()
    ca.read(n, path, format="glm")
    assert list(n.objects) == ["a"]

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="no pypower.bus objects"):
        ca.write(Model(), str(tmp_path / "a.raw"))
    with pytest.raises(ModelError, match="no pypower.bus objects"):
        ca.write(Model(), str(tmp_path / "a.ecf"))
    with pytest.raises(ModelError, match="format 'epc' cannot be written"):
        ca.write(Model(), str(tmp_path / "a.epc"))
    with pytest.raises(ModelError, match="format 'aux' cannot be written"):
        ca.write(Model(), str(tmp_path / "a.aux"))
    with pytest.raises(ModelError, match="format 'xyz' is not supported"):
        ca.read(Model(), "a.glm", format="xyz")

@pytest.mark.parametrize("module", [ca, ca.glm, ca.gldjson, ca.ppcase, ca.matpower, ca.psse, ca.pslf, ca.powerworld, ca.pandapower, ca.pgm, ca.powsybl, ca.dynawo, ca.cim, ca.cyme, ca.synergee, ca.dew, ca.opendss, ca.powerfactory, ca.etap, ca.openstef, ca.hypersim])
def test_docstring_examples(module, monkeypatch, request):
    if module in (ca.ppcase, ca.matpower, ca.psse, ca.pslf, ca.powerworld, ca.pandapower, ca.pgm, ca.powsybl, ca.dynawo, ca.cim, ca.powerfactory, ca.etap, ca.openstef, ca.hypersim):
        request.getfixturevalue("pypower")
    if module is ca.openstef:
        request.getfixturevalue("tape")
    if module in (ca.cyme, ca.synergee, ca.dew, ca.opendss):
        request.getfixturevalue("powerflow")
    monkeypatch.chdir(ROOT)
    from arras.oclass import Class # pylint: disable=import-outside-toplevel
    Class.reset()
    result = doctest.testmod(module, optionflags=doctest.ELLIPSIS)
    assert result.failed == 0
