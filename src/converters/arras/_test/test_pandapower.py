"""Tests of `converters.arras.pandapower` (need `module pypower`)

The power flow tests also need `pypower8` (an `arras-pypower`
requirement): they solve the PYPOWER case written from the model and
compare the bus voltages with the pandapower results stored in the file.
"""

import json
import math
import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.pandapower as pandapower
import converters.arras.ppcase as ppcase
import converters.arras.glm as glm
from converters.arras import _pypower

DATA = os.path.join(os.path.dirname(__file__), "data")

def _path(name):
    return os.path.join(DATA, name)

def _objects(model, prefix):
    return [x for x in model.objects if x.startswith(prefix)]

def _solve(model):
    """Bus voltages `{bus_i: (Vm, Va)}` of a PYPOWER power flow of a model,
    with each DC line as a pair of generators holding the line voltage set
    points, as pandapower models it"""
    np = pytest.importorskip("numpy")
    runpf = pytest.importorskip("pypower8.runpf").runpf
    ppoption = pytest.importorskip("pypower8.ppoption").ppoption
    data = _pypower.to_ppc(model)
    gen, bus = [list(x) for x in data["gen"]], [list(x) for x in data["bus"]]
    for row in data.get("dcline", []):
        for number, pg, vg in ((row[0], -row[3], row[7]), (row[1], row[4], row[8])):
            gen.append([number, pg, 0, 1e9, -1e9, vg, data["baseMVA"], row[2], 1e9, -1e9]
                + [0] * 11)
            for x in bus:
                if x[0] == number and x[1] == 1:
                    x[1] = 2
    case = {"version": "2", "baseMVA": data["baseMVA"], "bus": np.array(bus, float),
        "gen": np.array(gen, float), "branch": np.array(data["branch"], float)}
    result, success = runpf(case, ppoption(VERBOSE=0, OUT_ALL=0))
    assert success
    return {int(x[0]): (x[7], x[8]) for x in result["bus"]}

def _results(name):
    """pandapower results `{bus_i: (vm_pu, va_degree)}` stored in a file"""
    with open(_path(name), encoding="utf-8") as fh:
        res = json.loads(json.load(fh)["_object"]["res_bus"]["_object"])
    columns = res["columns"]
    out = {}
    for index, row in zip(res["index"], res["data"]):
        values = dict(zip(columns, row))
        if values["vm_pu"] is not None and not math.isnan(values["vm_pu"]):
            out[index + 1] = (values["vm_pu"], values["va_degree"])
    return out

@pytest.mark.usefixtures("pypower")
def test_case14():
    m = Model()
    notes = pandapower.read(m, _path("case14_pandapower.json"))
    assert notes == ["pandapower version 3.5.6"]
    assert len(_objects(m, "pp_bus_")) == 14
    assert len(_objects(m, "pp_gen_")) == 5
    assert len(_objects(m, "pp_branch_")) == 20
    assert len(_objects(m, "pp_gencost_")) == 5
    assert m.get_property("pp_bus_1", "type") == "REF"
    assert m.globals.get("pypower::baseMVA") == "+100 MVA"
    # the network was made from the PYPOWER case: the tables match it
    n = Model()
    ppcase.read(n, _path("case14.py"))
    ours, theirs = _pypower.to_ppc(m), _pypower.to_ppc(n)
    for a, b in zip(ours["bus"], theirs["bus"]):
        assert a[:7] == pytest.approx(b[:7])
    # pandapower lists lines before transformers
    for a, b in zip(sorted(ours["branch"]), sorted(theirs["branch"])):
        assert a[:5] == pytest.approx(b[:5], abs=1e-9)
        assert (a[8] or 1.0) == pytest.approx(b[8] or 1.0) and a[9] == pytest.approx(b[9])
    for a, b in zip(ours["gen"], theirs["gen"]):
        assert (a[0], a[5]) == pytest.approx((b[0], b[5]))
    for a, b in zip(ours["gencost"], theirs["gencost"]):
        assert a[:7] == pytest.approx(b[:7])

@pytest.mark.usefixtures("pypower")
@pytest.mark.parametrize("name,dvm,dva", [
    ("case14_pandapower.json", 1e-9, 1e-7),
    # example_simple: transformer iron losses are dropped
    ("example_simple.json", 1e-5, 0.01),
    # elements: iron losses, line conductance, and voltage dependent loads are dropped
    ("pandapower_elements.json", 1e-4, 0.05),
    # written by pandapower 2: phase shifters, 3-winding transformer tap, negative i0_percent
    ("pandapower2_shifters.json", 1e-9, 1e-7),
    ])
def test_power_flow(name, dvm, dva):
    m = Model()
    pandapower.read(m, _path(name))
    solved, expected = _solve(m), _results(name)
    assert expected
    for bus, (vm, va) in expected.items():
        if bus not in solved: # joined to another bus by a bus-bus switch
            continue
        assert solved[bus][0] == pytest.approx(vm, abs=dvm), f"Vm of bus {bus}"
        assert solved[bus][1] == pytest.approx(va, abs=dva), f"Va of bus {bus}"

@pytest.mark.usefixtures("pypower")
def test_elements():
    m = Model()
    notes = pandapower.read(m, _path("pandapower_elements.json"))
    assert notes[0] == "pandapower version 3.5.6"
    for text in ("1 bus(es) joined to another by closed bus-bus switches",
            "1 voltage dependent load(s) converted as constant power loads",
            "1 line(s) have shunt conductance",
            "added bus(es) 14 as star points of 3-winding transformers",
            "2 transformer winding(s) have iron losses",
            "1 closed bus-bus switch(es) with impedance converted to branches",
            "1 bus(es) not connected to a reference bus set out of service",
            "1 cost row(s) of elements other than external grids and generators"):
        assert any(x.startswith(text) for x in notes), text
    # bus 8 (index 7) is joined to bus 7; bus 11 is out of service; bus 10
    # is behind an open line switch; bus 12 is the extended ward's internal
    # bus, 13 the open end of the line to bus 10, and 14 the star bus
    names = _objects(m, "pp_bus_")
    assert "pp_bus_8" not in names and len(names) == 13
    assert m.get_property("pp_bus_11", "type") == "NONE"
    assert m.get_property("pp_bus_10", "type") == "NONE"
    assert m.get_property("pp_bus_12", "type") == "PV"
    assert m.get_property("pp_bus_6", "type") == "PV"
    assert m.get_property("pp_bus_14", "baseKV") == "230 kV"
    assert m.get_property("pp_bus_1", "latitude") == "37"
    assert m.get_property("pp_bus_2", "longitude") == "-122.01"
    data = _pypower.to_ppc(m)
    assert len(data["gen"]) == 3 and len(data["branch"]) == 12
    # loads: bus 3 has a load (60 + 6 asymmetric) and a shunt of -15 MVAr x 2
    # steps at 110 kV on a 115 kV bus
    bus3 = data["bus"][2]
    assert bus3[2:4] == pytest.approx([66.0, 20.1])
    assert bus3[5] == pytest.approx(30 * (115 / 110) ** 2)
    # the 3-winding transformer: three branches to the star bus, 30 degrees on lv
    star = [x for x in data["branch"] if 14 in x[:2]]
    assert len(star) == 3 and sorted(x[9] for x in star) == pytest.approx([0, 0, 30])
    # the open line ends at bus 13 and the line to bus 10 is out of service
    assert any(x[:2] == [1, 13] and x[10] == 1 for x in data["branch"])
    # the DC line: Pt = Pf (1 - 1 %) - 0.5 MW
    assert data["dcline"][0][:5] == pytest.approx([1, 6, 1, 20, 19.3])
    assert data["dcline"][0][15:] == pytest.approx([0.5, 0.01])
    # costs: ext_grid polynomial, gen linear, xward zero
    assert data["gencost"][0][:7] == pytest.approx([2, 0, 0, 3, 0.01, 20, 0])
    assert data["gencost"][1][:7] == pytest.approx([2, 0, 0, 3, 0, 30, 100])
    # the model writes as GLM and PY and reads back the same
    n = Model()
    glm.read(n, glm.write(m))
    assert ppcase.write(n) == ppcase.write(m)

@pytest.mark.usefixtures("pypower")
def test_pandapower2():
    m = Model()
    notes = pandapower.read(m, _path("pandapower2_shifters.json"))
    assert notes == ["pandapower version 2.14.10", "added bus(es) 6 as star points of 3-winding transformers"]
    # bus_geodata (x, y) of pandapower 2
    assert (m.get_property("pp_bus_2", "latitude"), m.get_property("pp_bus_2", "longitude")) == ("49.1", "8.1")
    data = _pypower.to_ppc(m)
    # the negative i0_percent makes a capacitive magnetizing susceptance (branch 1:
    # transformers come before 3-winding transformers)
    assert data["branch"][0][4] > 0
    # pandapower 3 makes it inductive, and a note says so
    with open(_path("pandapower2_shifters.json"), encoding="utf-8") as fh:
        net = json.load(fh)
    net["_object"]["version"] = "3.0.0"
    n = Model()
    notes = pandapower.read(n, json.dumps(net))
    assert notes[0] == "pandapower version 3.0.0"
    assert any(x.startswith("1 transformer winding(s) have a negative i0_percent") for x in notes)
    assert _pypower.to_ppc(n)["branch"][0][4] == pytest.approx(-data["branch"][0][4])

@pytest.mark.usefixtures("pypower")
def test_format(tmp_path):
    # a .json file that holds a pandapower network is read as pandapower
    assert ca.format_of("network.json") == "json"
    m = Model()
    assert ca.read(m, _path("example_simple.json"))[0] == "pandapower version 3.5.6"
    n = Model()
    with open(_path("example_simple.json"), encoding="utf-8") as fh:
        text = fh.read()
    path = tmp_path / "network.txt"
    path.write_text(text, encoding="utf-8")
    ca.read(n, str(path), format="pandapower")
    assert ppcase.write(n) == ppcase.write(m)
    k = Model()
    pandapower.read(k, text)
    assert ppcase.write(k) == ppcase.write(m)
    with pytest.raises(ModelError, match="cannot be written"):
        ca.write(m, str(tmp_path / "out.json"), format="pandapower")

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="invalid pandapower network: not JSON"):
        pandapower.read(Model(), "{not json")
    with pytest.raises(ModelError, match="no pandapowerNet object"):
        pandapower.read(Model(), '{"objects": {}}')
    with pytest.raises(ModelError, match="unable to read"):
        pandapower.read(Model(), str(tmp_path / "missing.json"))
    with open(_path("example_simple.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    line = data["_object"]["line"]
    table = json.loads(line["_object"])
    table["data"][0][table["columns"].index("to_bus")] = 99
    line["_object"] = json.dumps(table)
    with pytest.raises(ModelError, match="line refers to bus 99, which is not defined"):
        pandapower.read(Model(), json.dumps(data))
