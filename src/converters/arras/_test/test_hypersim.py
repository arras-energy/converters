"""Tests of `converters.arras.hypersim`, `_hypersim`, and the PSS/E writer `_rawwrite`

The RAW writer is checked by reading its files back with
`converters.arras._psse`; the HYPERSIM extract reader by the IEEE 14-bus
case written as an extract by `data/make_hypersim.py`, which must read back
into the tables and the power flow (with `pypower8`) of `case14.py`. No
test runs HYPERSIM: the scripts are checked for their calls and compiled.
"""

import json
import math
import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.hypersim as hypersim
import converters.arras.psse as psse
import converters.arras.ppcase as ppcase
from converters.arras import _pypower, _hypersim
from converters.arras._pypower import parse_py
from converters.arras._psse import parse_raw
from converters.arras._rawwrite import dump_raw, RawWriteError

DATA = os.path.join(os.path.dirname(__file__), "data")

def _path(name):
    return os.path.join(DATA, name)

def _case14():
    with open(_path("case14.py"), encoding="utf-8") as fh:
        return parse_py(fh.read(), "case14")

def _same(ours, theirs, abs_=1e-12):
    """Tables of the same rows (to a tolerance)"""
    assert len(ours) == len(theirs)
    for a, b in zip(ours, theirs):
        assert list(a) == pytest.approx(list(b), abs=abs_)

def _lines_first(rows):
    """Branch rows with the lines before the transformers, as the RAW
    writer orders them"""
    return [x for x in rows if not (x[8] or x[9])] + [x for x in rows if x[8] or x[9]]

#
# PSS/E RAW writer
#
@pytest.mark.parametrize("revision", [32, 34, 35])
def test_raw_round_trip(revision):
    data = _case14()
    for row in data["bus"]:
        row[9] = 132.0 if row[0] <= 5 else 33.0
    text, notes = dump_raw(data, revision, "IEEE 14", "two")
    assert text.splitlines()[0].split(",")[:3] == ["0", " 100", f" {revision}"]
    assert notes == ["5 gencost row(s) not written: a RAW file has no cost data"]
    back, more = parse_raw(text)
    assert back["psse_revision"] == revision
    assert not more
    _same(back["bus"], data["bus"])
    _same(back["gen"], [row[:10] + [0.0] * 11 for row in data["gen"]])
    _same(back["branch"], _lines_first(data["branch"]))
    assert ("@!" in text) == (revision >= 34)
    assert ("SYSTEM-WIDE" in text) == (revision >= 34)
    assert ("SUBSTATION" in text) == (revision == 35)

def test_raw_details():
    data = {"baseMVA": 50, "bus": [[1, 3, 0, 0, 0, 0, 1, 1, 0, 0, 1, 1.1, 0.9],
            [2, 1, 10, 5, 1, -2, 2, 1, 0, 0, 3, 1.1, 0.9]],
        "gen": [[1, 10, 0, 50, -50, 1.02, 0, 1, 20, 0, 1] + [0.0] * 10,
            [1, 5, 0, 50, -50, 1.02, 60, 0, 20, 0]],
        "branch": [[1, 2, 0.01, 0.1, 0.02, 10, 20, 30, 0, 0, 1],
            [1, 2, 0.01, 0.1, 0.02, 10, 20, 30, 0, 0, 0, -30, 30],
            [1, 2, 0, 0.05, 0.01, 0, 0, 0, 0, 5, 1, -360, 360]],
        "gencost": [[2, 0, 0, 2, 1, 0]], "dcline": [[1, 2, 1, 1, 1] + [0.0] * 12]}
    text, notes = dump_raw(data, 35)
    assert notes == ["2 bus(es) have no base voltage; written with BASKV = 1 kV",
        "1 generator(s) have values after Pmin (capability curve, ramp rates, participation "
        "factor), which a RAW file cannot hold",
        "1 branch(es) have angle limits, which a RAW file cannot hold",
        "1 transformer(s) have line charging b, which a RAW transformer record cannot hold",
        "1 gencost row(s) not written: a RAW file has no cost data",
        "1 DC line(s) not written: PYPOWER DC lines have no converter data for a RAW "
        "two-terminal DC record"]
    back, _ = parse_raw(text)
    assert [row[1] for row in back["gen"]] == [10, 5]
    assert [row[6] for row in back["gen"]] == [50, 60]      # MBASE 0 means the system base
    assert [row[7] for row in back["gen"]] == [1, 0]
    assert [row[10] for row in back["branch"]] == [1, 0, 1]
    assert back["branch"][2][8:10] == [1.0, 5.0]           # ratio 0 with an angle: 1
    assert back["bus"][1][2:6] == [10, 5, 1, -2]
    assert "2,'2 '," in text and "1,2,'1 '," in text and "1,2,'2 '," in text
    for bad in ({"bus": []}, {"bus": [[1] * 13], "gen": [[3] + [0] * 9]},
            {"bus": [[1] * 13], "branch": [[1, 3] + [0] * 9]}):
        with pytest.raises(RawWriteError):
            dump_raw(bad)
    with pytest.raises(RawWriteError, match="revision 33"):
        dump_raw(data, 33)

@pytest.mark.usefixtures("pypower")
def test_psse_write(tmp_path):
    m = Model()
    ppcase.read(m, _path("case14.py"))
    text = psse.write(m, str(tmp_path / "case14.raw"), revision=34)
    assert (tmp_path / "case14.raw").read_text(encoding="utf-8") == text
    assert text.splitlines()[1] == "case14"
    n = Model()
    assert ca.read(n, str(tmp_path / "case14.raw"))[0] == "PSS/E revision 34"
    ours, theirs = _pypower.to_ppc(n), _pypower.to_ppc(m)
    _same(ours["bus"], [row[:9] + [1.0] + row[10:] for row in theirs["bus"]])
    _same(ours["branch"], _lines_first(theirs["branch"]))
    assert ca.write(m, str(tmp_path / "x.raw")) == psse.write(m, str(tmp_path / "x.raw"))
    with pytest.raises(ModelError, match="revision 30"):
        psse.write(m, revision=30)
    with pytest.raises(ModelError, match="no pypower.bus"):
        psse.write(Model())

#
# HYPERSIM export
#
@pytest.mark.usefixtures("pypower")
def test_write(tmp_path):
    m = Model()
    ppcase.read(m, _path("case14.py"))
    script = hypersim.write(m, str(tmp_path / "case14.ecf"), revision=32,
        replace_machines=True, group_machines=False)
    assert sorted(os.listdir(tmp_path)) == ["case14.raw", "case14_hypersim.py"]
    assert (tmp_path / "case14_hypersim.py").read_text(encoding="utf-8") == script
    raw = (tmp_path / "case14.raw").read_text(encoding="utf-8")
    assert parse_raw(raw)[0]["psse_revision"] == 32
    compile(script, "case14_hypersim.py", "exec")
    calls = [x.split("HyWorksApi.")[1].split("(")[0] for x in script.splitlines()
        if "HyWorksApi." in x and not x.startswith(" ")]
    assert calls == ["startAndConnectHypersim", "newDesign", "importPSSE", "saveDesignAs",
        "closeDesign", "closeHyperWorks"]
    assert "RAW = os.path.join(HERE, 'case14.raw')" in script
    assert "DESIGN = os.path.join(HERE, 'case14.ecf')" in script
    assert "replaceMachines=True" in script and "groupMachinesWithControls=False" in script
    assert "- 14 bus(es) have no base voltage" in script     # notes in the docstring
    # the format table writes .ecf this way
    other = tmp_path / "other"
    other.mkdir()
    assert ca.write(m, str(other / "c.ecf")).startswith('"""Build the HYPERSIM design c.ecf')
    assert sorted(os.listdir(other)) == ["c.raw", "c_hypersim.py"]
    with pytest.raises(ModelError, match="revision 33"):
        hypersim.write(m, str(tmp_path / "x.ecf"), revision=33)

def test_extract_script(tmp_path):
    design = str(tmp_path / "case14.ecf")
    script = hypersim.extract_script(design)
    assert (tmp_path / "case14_extract.py").read_text(encoding="utf-8") == script
    compile(script, "case14_extract.py", "exec")
    for call in ("startAndConnectHypersim()", "openDesign(DESIGN)", "analyze()",
            "getAllDevicesNames", "getAllComponentParameters", "getComponentParameter",
            "getDevicePins", "closeDesign(DESIGN)", "closeHyperWorks()"):
        assert call in script
    assert "OUTPUT = os.path.join(HERE, 'case14_hypersim.json')" in script
    assert hypersim.extract_script(design, "") == script.replace("case14_extract.py",
        "case14_extract.py")
    assert sorted(os.listdir(tmp_path)) == ["case14_extract.py"]
    hypersim.extract_script(design, str(tmp_path / "x.py"))
    assert (tmp_path / "x.py").exists()

def test_extract_script_runs(tmp_path, monkeypatch):
    """Run the extract script with a stand-in for HyWorksApiGRPC that
    returns parameters and pins as dicts"""
    api = tmp_path / "api"
    api.mkdir()
    (api / "HyWorksApiGRPC.py").write_text('''
DEVICES = {"PI1": {"length": ["10", "km"], "Rseq": ["0.3,0.1", "Ohm/km"]}, "LD1": {"P0": ["5", "MW"]}}
PINS = {"PI1": [{"name": "net_1", "signal": "B1"}, {"name": "net_2", "signal": "B2"}],
    "LD1": [{"pin": "net_1", "signalName": "B2"}]}
def startAndConnectHypersim(): pass
def openDesign(path): pass
def analyze(): pass
def getVersion(): return "2025.2.1"
def getAllDevicesNames(): return list(DEVICES)
def getAllComponentParameters(name):
    return [{"name": key, "label": key.upper()} for key in DEVICES[name]] + [42]
def getComponentParameter(name, attr): return DEVICES[name][attr]
def getDevicePins(name): return PINS[name]
def closeDesign(path): pass
def closeHyperWorks(): pass
''', encoding="utf-8")
    hypersim.extract_script(str(tmp_path / "case.ecf"))
    monkeypatch.setenv("HYPERSIM_DIR", "")
    monkeypatch.syspath_prepend(str(api))
    import runpy     # pylint: disable=import-outside-toplevel
    runpy.run_path(str(tmp_path / "case_extract.py"), run_name="__main__")
    extract = json.loads((tmp_path / "case_hypersim.json").read_text(encoding="utf-8"))
    assert extract["hypersim"] == "2025.2.1"
    assert extract["devices"][0]["parameters"]["Rseq"] == {"label": "RSEQ", "unit": "Ohm/km",
        "value": "0.3,0.1"}
    assert extract["devices"][0]["pins"] == {"net_1": "B1", "net_2": "B2"}
    assert extract["devices"][1]["pins"] == {"net_1": "B2"}
    assert extract["devices"][0]["raw"]["parameters"][-1] == 42
    assert _hypersim.load_extract(str(tmp_path / "case_hypersim.json"))["version"] == 1

#
# HYPERSIM import
#
def test_regenerate(tmp_path):
    """`data/hypersim_case14.json` is what `make_hypersim.py` writes"""
    import runpy     # pylint: disable=import-outside-toplevel
    module = runpy.run_path(_path("make_hypersim.py"))
    module["main"](str(tmp_path))
    assert json.loads((tmp_path / "hypersim_case14.json").read_text(encoding="utf-8")) \
        == json.loads(open(_path("hypersim_case14.json"), encoding="utf-8").read())

def test_extract_to_ppc():
    extract = _hypersim.load_extract(_path("hypersim_case14.json"))
    data, notes = _hypersim.extract_to_ppc(extract)
    assert notes == [
        "14 bus(es) numbered in the natural order of their signal names (1 = BUS1, 14 = BUS14)",
        "devices not converted: 1 Fault, 1 Point-On-Wave",
        "1 transformer(s) have a delta winding; the phase shift of their connection is not "
        "converted",
        "1 transformer(s) have magnetizing impedance (Rm, Lm), which is not converted",
        "5 load(s) vary with voltage (np, nq); converted as constant power loads"]
    case = _case14()
    assert [row[9] for row in data["bus"]] == pytest.approx([132.0] * 5 + [33.0] * 9)
    for ours, theirs in zip(data["bus"], case["bus"]):
        assert ours[:7] == pytest.approx(theirs[:7], abs=1e-9)
    assert data["bus"][0][7] == 1.06 and data["bus"][1][7] == 1.045
    branch = _lines_first(case["branch"])
    for ours, theirs in zip(data["branch"], branch):
        assert ours[:5] + ours[8:11] == pytest.approx(theirs[:5] + theirs[8:11], abs=1e-8)
    _same([row[:3] + row[4:6] for row in data["gen"]],
        [[1, 232.4, 0, -9999, 1.06], [2, 40, 0, -40, 1.045], [3, 0, 0, 0, 1.01],
         [6, 0, 0, -6, 1.07], [8, 0, 0, -6, 1.09]])
    assert [row[3] for row in data["gen"]] == [9999.0, 50, 40, 24, 24]

@pytest.mark.usefixtures("pypower")
def test_read_case14():
    m = Model()
    notes = hypersim.read(m, _path("hypersim_case14.json"))
    assert len(notes) == 5
    assert m.get_property("pp_bus_1", "type") == "REF"
    assert m.get_property("pp_bus_2", "type") == "PV"
    assert sum(1 for x in m.objects if x.startswith("pp_branch_")) == 20
    # the format table reads an extract named .json, and a design through its extract
    n = Model()
    assert ca.read(n, _path("hypersim_case14.json")) == notes
    assert _pypower.to_ppc(n) == _pypower.to_ppc(m)

@pytest.mark.usefixtures("pypower")
def test_power_flow():
    np = pytest.importorskip("numpy")
    runpf = pytest.importorskip("pypower8.runpf").runpf
    ppoption = pytest.importorskip("pypower8.ppoption").ppoption
    case14 = pytest.importorskip("pypower8.case14").case14
    m = Model()
    hypersim.read(m, _path("hypersim_case14.json"))
    data = _pypower.to_ppc(m)
    case = {"version": "2", "baseMVA": data["baseMVA"],
        **{x: np.array(data[x], float) for x in ("bus", "gen", "branch")}}
    ours, ok1 = runpf(case, ppoption(VERBOSE=0, OUT_ALL=0))
    theirs, ok2 = runpf(case14(), ppoption(VERBOSE=0, OUT_ALL=0))
    assert ok1 and ok2
    assert ours["bus"][:, 7:9] == pytest.approx(theirs["bus"][:, 7:9], abs=1e-8)

@pytest.mark.usefixtures("pypower")
def test_read_design(tmp_path):
    design = tmp_path / "case14.ecf"
    design.write_bytes(b"\x00binary")
    with pytest.raises(ModelError, match="cannot be read directly; run the script of "
            "extract_script"):
        ca.read(Model(), str(design))
    (tmp_path / "case14_hypersim.json").write_text(
        open(_path("hypersim_case14.json"), encoding="utf-8").read(), encoding="utf-8")
    m = Model()
    assert len(ca.read(m, str(design))) == 5

def _extract(*devices, **extra):
    return {"format": "converters.arras.hypersim", "version": 1, "devices": list(devices),
        **extra}

def test_small_networks():
    line = {"name": "L1", "pins": {"net_1": "A", "net_2": "B"},
        "parameters": {"length": "10", "vBase": {"value": "66.395", "label": "Base voltage (rmsLL)"},
            "Rseq": "=x.R", "R": "0.3,0.1", "L": "0.001", "C": "1e-8"}}
    data, notes = _hypersim.extract_to_ppc(_extract(
        line,
        {"name": "BRK1", "type": "Breaker 3-ph", "pins": {"net_1": "B", "net_2": "C"}},
        {"name": "SRC", "type": "AC V Source", "pins": {"net_1": "A", "net_2": "B"},
         "parameters": {"LFtype": {"value": "1", "label": "Type"}}},
        {"name": "LD", "type": "Dynamic Load", "pins": {"net_1": "C"},
         "parameters": {"status": {"value": "Disable", "label": "Dynamic load status"},
             "P0": "5"}},
        {"name": "LD2", "pins": {"net_1": "C"}, "parameters": {"P": ["2000", "kW"],
            "Q": ["1", "Mvar"]}},
        {"name": "RL", "type": "RL grounded", "pins": {"net_1": "C"},
         "parameters": {"R": "1000", "L": ["100", "mH"], "C": "x"}},
        {"name": "T3", "type": "3 Winding Transformer", "pins": {"net_1": "C"}},
        {"name": "X", "pins": {"net_1": "A"}, "parameters": {}},
        {"name": "Y", "type": "PQ load", "pins": {"net_1": "gnd"}}), base_mva=10)
    assert notes == [
        "3 bus(es) numbered in the natural order of their signal names (1 = A, 3 = C)",
        "Y: no network pin is connected to a bus; not converted",
        "devices not converted: 1 unknown type",
        "L1: parameter 'Rseq' is an expression (=x.R); not evaluated",
        "SRC: connected to 2 buses; taken at A",
        "SRC: load flow type '1' not understood; taken as PQ",
        "T3: a winding is not connected or has no rated voltage; not converted",
        "no swing source; the case has no reference bus",
        "1 breaker(s) or switch(es) converted to closed branches of reactance 0.0001 pu "
        "(their state is not read)",
        "1 disabled load(s) not converted"]
    assert [row[9] for row in data["bus"]] == pytest.approx([66.395] * 3)
    zb = 66.395 ** 2 / 10
    w = 2 * math.pi * 60
    assert data["branch"][0][2:5] == pytest.approx([1.0 / zb, w * 0.01 / zb, w * 1e-7 * zb])
    assert data["branch"][1][2:4] == [0, 1e-4]
    assert data["bus"][2][2:6] == pytest.approx([2, 1, 66.395 ** 2 / 1000,
        -66.395 ** 2 / (w * 0.1)])
    assert data["gen"][0][:2] == [1, 0]

def test_notes_order():
    """The bus numbering is the first note"""
    _, notes = _hypersim.extract_to_ppc(_extract(
        {"name": "X", "type": "PQ load", "pins": {"net_1": "GND"}},
        {"name": "L", "type": "Dynamic Load", "pins": {"net_1": "A"},
         "parameters": {"P0": "1", "vBase": "10"}}))
    assert notes[0].startswith("1 bus(es) numbered")
    assert notes[1] == "X: no network pin is connected to a bus; not converted"

def test_units():
    assert _hypersim.unit_factor("kW", "MW") == pytest.approx(1e-3)
    assert _hypersim.unit_factor("mvar", "Mvar") == 1
    assert _hypersim.unit_factor("uF/km", "F/km") == pytest.approx(1e-6)
    assert _hypersim.unit_factor("Ohm/m", "ohm/km") == pytest.approx(1e3)
    assert _hypersim.unit_factor("Ω", "ohm") == 1
    assert _hypersim.unit_factor("kV rmsLL", "kV") == 1
    assert _hypersim.unit_factor("V", "kV") == pytest.approx(1e-3)
    assert _hypersim.unit_factor("pu", "MW") == 1
    assert _hypersim.unit_factor("H", "ohm") is None
    assert _hypersim.unit_factor("furlong", "km") is None
    _, notes = _hypersim.extract_to_ppc(_extract(
        {"name": "L", "type": "Dynamic Load", "pins": {"net_1": "A"},
         "parameters": {"P0": ["1", "H"], "vBase": "10"}}))
    assert "L: unit 'H' of 'P0' is not 'MW'; value used as MW" in notes

def test_classify():
    def kind(**device):
        return _hypersim.classify(device)
    assert kind(type="PI Section, 12-ph") == "line"
    assert kind(type="Constant Param, 3-ph with Fault") == "line"
    assert kind(type="2 Winding 3 Phase Saturable Transformer with Tap Changer") == "transformer"
    assert kind(type="Load Flow Equivalent") == "source"
    assert kind(type="Synchronous Machine (pu Fundamental)") == "source"
    assert kind(type="PQ Load with Load-Flow") == "load"
    assert kind(type="Circuit Breaker") == "switch"
    assert kind(type="RLC grounded") == "shunt"
    assert kind(type="Sine") is None
    pins = {"net_1": "A", "net_2": "B"}
    assert kind(pins=pins, parameters={"length": "1"}) == "line"
    assert kind(pins=pins, parameters={"V1": "1", "V2": "2"}) == "transformer"
    assert kind(pins={"net_1": "A"}, parameters={"x": {"value": "PV", "label": "Type"}}) == "source"
    assert kind(pins={"net_1": "A"}, parameters={"P0": "1", "Q0": "1"}) == "load"
    assert kind(pins={"net_1": "A"}, parameters={"P0": "1"}) is None
    custom = {**_hypersim.BLOCKS, "line": {**_hypersim.BLOCKS["line"],
        "length": (("km",), None, "km")}}
    assert _hypersim.classify({"pins": pins, "parameters": {"km": "1"}}, custom) == "line"

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="not a HYPERSIM extract"):
        hypersim.read(Model(), '{"devices": []}')
    with pytest.raises(ModelError, match="not JSON"):
        hypersim.read(Model(), '{"format": ')
    with pytest.raises(ModelError, match="newer than 1"):
        hypersim.read(Model(), json.dumps(_extract(version=2)))
    with pytest.raises(ModelError, match="no list of devices"):
        hypersim.read(Model(), '{"format": "converters.arras.hypersim", "devices": 3}')
    with pytest.raises(ModelError, match="no device of the extract is connected"):
        hypersim.read(Model(), json.dumps(_extract()))
    with pytest.raises(ModelError, match="no base voltage for bus"):
        hypersim.read(Model(), json.dumps(_extract({"name": "L", "type": "PQ load",
            "pins": {"net_1": "A"}, "parameters": {"P": "1"}})))
    with pytest.raises(ModelError, match="unable to read"):
        hypersim.read(Model(), str(tmp_path / "missing.json"))
    assert hypersim.is_extract('{"format": "converters.arras.hypersim"')
    assert not hypersim.is_extract('{"format": "pandapowerNet"')
