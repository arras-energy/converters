"""Tests of `converters.arras.matpower` and `_matpower` (need `module pypower`)

The power flow test also needs `pypower8` (an `arras-pypower`
requirement): it solves the case read from `case14.m` and compares the bus
voltages with those of PYPOWER's own `case14`.
"""

import math
import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.matpower as matpower
import converters.arras.ppcase as ppcase
import converters.arras.glm as glm
from converters.arras import _pypower
from converters.arras._matpower import parse_m, CaseError

DATA = os.path.join(os.path.dirname(__file__), "data")

def _path(name):
    return os.path.join(DATA, name)

def _objects(model, prefix):
    return [x for x in model.objects if x.startswith(prefix)]

def _same(ours, theirs, ratings=True):
    for table in ("bus", "gen", "branch", "gencost", "dcline"):
        assert len(ours.get(table, [])) == len(theirs.get(table, [])), table
        for a, b in zip(ours.get(table, []), theirs.get(table, [])):
            if table == "branch" and not ratings:
                a, b = a[:5] + a[8:], b[:5] + b[8:]
            assert a == pytest.approx(b), table

def test_parse_case14():
    data, notes = parse_m(open(_path("case14.m"), encoding="utf-8").read())
    assert data["version"] == "2" and data["baseMVA"] == 100
    assert [len(data[x]) for x in ("bus", "gen", "branch", "gencost")] == [14, 5, 20, 5]
    assert data["bus"][8] == [9, 1, 29.5, 16.6, 0, 19, 1, 1.056, -14.94, 0, 1, 1.06, 0.94]
    assert data["gencost"][0] == [2, 0, 0, 3, 0.0430292599, 20, 0]
    assert notes == ["'bus_name' (14 values) not added: module pypower has no property for it"]

@pytest.mark.usefixtures("pypower")
def test_case14():
    m = Model()
    notes = matpower.read(m, _path("case14.m"))
    assert len(notes) == 1
    assert len(_objects(m, "pp_bus_")) == 14
    assert len(_objects(m, "pp_gen_")) == 5
    assert len(_objects(m, "pp_branch_")) == 20
    assert len(_objects(m, "pp_gencost_")) == 5
    assert m.get_property("pp_bus_1", "type") == "REF"
    assert m.get_property("pp_gen_2", "parent") == "pp_bus_2"
    # MATPOWER's case14 and PYPOWER's case14 hold the same tables, but for
    # the branch ratings (0 in MATPOWER, 9900 MVA in PYPOWER)
    n = Model()
    ppcase.read(n, _path("case14.py"))
    _same(_pypower.to_ppc(m), _pypower.to_ppc(n), ratings=False)
    assert {x[5] for x in _pypower.to_ppc(m)["branch"]} == {0}

@pytest.mark.usefixtures("pypower")
def test_power_flow():
    np = pytest.importorskip("numpy")
    runpf = pytest.importorskip("pypower8.runpf").runpf
    ppoption = pytest.importorskip("pypower8.ppoption").ppoption
    case14 = pytest.importorskip("pypower8.case14").case14
    m = Model()
    matpower.read(m, _path("case14.m"))
    data = _pypower.to_ppc(m)
    case = {"version": "2", "baseMVA": data["baseMVA"],
        **{x: np.array(data[x], float) for x in ("bus", "gen", "branch")}}
    ours, ok1 = runpf(case, ppoption(VERBOSE=0, OUT_ALL=0))
    theirs, ok2 = runpf(case14(), ppoption(VERBOSE=0, OUT_ALL=0))
    assert ok1 and ok2
    assert ours["bus"][:, 7:9] == pytest.approx(theirs["bus"][:, 7:9], abs=1e-9)

@pytest.mark.usefixtures("pypower")
def test_dcline():
    m = Model()
    notes = matpower.read(m, _path("t_case9_dcline.m"))
    assert notes == ["'dclinecost' data not added: module pypower has no class for it"]
    assert len(_objects(m, "pp_dcline_")) == 4
    assert m.get_property("pp_bus_30", "type") == "PV"
    data = _pypower.to_ppc(m)
    assert data["dcline"][0] == pytest.approx([30, 4, 1, 10, 8.9, 0, 0, 1.01, 1, 1, 10,
        -10, 10, -10, 10, 1, 0.01])
    assert data["gencost"][0][:12] == pytest.approx([1, 0, 0, 4, 0, 0, 100, 2500, 200, 5500, 250, 7250])

@pytest.mark.usefixtures("pypower")
def test_version1():
    m = Model()
    notes = matpower.read(m, _path("case4_v1.m"))
    assert notes == ["version 1 case converted to version 2",
        "1 statement(s) not evaluated (only literal assignments are read)",
        "'areas' data not added: module pypower has no class for it"]
    assert m.globals.get("pypower::baseMVA") == "+50 MVA"
    data = _pypower.to_ppc(m)
    assert data["gen"][0][:10] == [4, 318, 0, math.inf, -math.inf, 1.02, 100, 1, math.inf, 0]
    assert data["gen"][0][10:] == [0] * 11
    # a row continued with `...`, and version 1 angle limits
    assert data["branch"][2] == pytest.approx([2, 4, 0.00744, 0.0372, 0.0775, 250, 250, 250, 0, 0, 1, -360, 360])
    # a row with commas, and a row ended by a line break
    assert data["bus"][3][:4] == [4, 2, 80, 49.58]
    assert data["bus"][2][:4] == [3, 1, 200, 123.94]
    # arithmetic
    assert data["gencost"][1] == pytest.approx([2, 0, 0, 3, 0.01, 40, 0])
    # the computed statement is not run
    assert data["gen"][0][8] == math.inf

def test_parse_text():
    text = """
mpc.version = '2';  % comment ' with a quote
mpc.baseMVA = 100;
%{
mpc.baseMVA = 1;
%}
mpc.bus = [1 3 0 0 0 0 1 1 0 135 1 1.05 0.95; 2 1 10 -5 0 0 1 1 0 135 1 1.05 0.95];
mpc.gen = [1 10 0 10 -10 1 100 1 20 0];
mpc.branch = [1 2 0.01 0.1 0 0 0 0 0 0 1 -360 360];
other.bus = [1];
mpc.bus_name = {'one'; 'it''s two'};
mpc.gen(:, 9) = 2;
"""
    data, notes = parse_m(text)
    assert data["baseMVA"] == 100
    assert data["bus"][1][3] == -5
    assert len(data["gen"][0]) == 21
    assert notes == ["'bus_name' (2 values) not added: module pypower has no property for it",
        "1 assignment(s) to other variables not read (other.bus)",
        "1 statement(s) not evaluated (only literal assignments are read)"]

def test_parse_errors():
    with pytest.raises(CaseError, match="case has no 'gen'"):
        parse_m("mpc.baseMVA = 100;\nmpc.bus = [1 3 0 0 0 0 1 1 0 135 1 1.05 0.95];\nmpc.branch = [];")
    with pytest.raises(CaseError, match="is not closed"):
        parse_m("mpc.baseMVA = 100;\nmpc.bus = [1 3 0;\n")
    with pytest.raises(CaseError, match="bus: 'x' is not a number"):
        parse_m("mpc.baseMVA = 100;\nmpc.bus = [1 x];")
    with pytest.raises(CaseError, match="bus row 1 has 3 columns"):
        parse_m("mpc.baseMVA = 100;\nmpc.bus = [1 3 0];\nmpc.gen = [];\nmpc.branch = [];")
    with pytest.raises(CaseError, match="version '3' is not supported"):
        parse_m("mpc.version = '3';\nmpc.baseMVA = 100;\nmpc.bus = [];\nmpc.gen = [];\nmpc.branch = [];")

@pytest.mark.usefixtures("pypower")
def test_round_trip(tmp_path):
    m = Model()
    matpower.read(m, _path("t_case9_dcline.m"))
    path = str(tmp_path / "case9 dc.m")
    text = matpower.write(m, path)
    assert text.startswith("function mpc = case\n")
    assert open(path, encoding="utf-8").read() == text
    n = Model()
    assert matpower.read(n, path) == []
    _same(_pypower.to_ppc(n), _pypower.to_ppc(m))
    # through GLM
    g = Model()
    glm.read(g, glm.write(m))
    _same(_pypower.to_ppc(g), _pypower.to_ppc(m))
    # infinite values are written as MATLAB writes them
    v = Model()
    matpower.read(v, _path("case4_v1.m"))
    assert "\t4\t318\t0\tInf\t-Inf\t1.02\t" in matpower.write(v, name="case4")
    assert matpower.write(v, name="case4").startswith("function mpc = case4\n")

@pytest.mark.usefixtures("pypower")
def test_formats(tmp_path):
    assert ca.format_of("case14.m") == "matpower"
    m = Model()
    assert len(ca.read(m, _path("case14.m"))) == 1
    path = str(tmp_path / "out.m")
    ca.write(m, path)
    n = Model()
    assert ca.read(n, path) == []
    assert len(_objects(n, "pp_branch_")) == 20

def test_errors():
    with pytest.raises(ModelError, match="unable to read"):
        matpower.read(Model(), "no-such-file.m")
    with pytest.raises(ModelError, match="invalid MATPOWER case: case has no 'bus'"):
        matpower.read(Model(), "mpc.baseMVA = 100;\n")
