"""Tests of `converters.arras.pslf` and `_pslf` (`read()` tests need `module pypower`)"""

import os

import pytest

from arras.model import Model, ModelError

import converters.arras.pslf as pslf
import converters.arras.ppcase as ppcase
import converters.arras.glm as glm
from converters.arras._pslf import parse_epc
from converters.arras._pypower import parse_py

DATA = os.path.join(os.path.dirname(__file__), "data")

def _text(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as fh:
        return fh.read()

def _close(a, b, tol=1e-9):
    return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))

def test_ieee14_tables():
    # the EPC case holds the values of case14.py (with 138 kV bus base voltages)
    data, notes = parse_epc(_text("ieee14.epc"))
    ref = parse_py(_text("case14.py"), "case14")
    assert data["pslf_title"] == "IEEE 14-bus test case (PYPOWER case14) in PSLF EPC layout"
    assert notes == ["PSLF data not converted (records): 1 area, 1 zone"]
    assert data["baseMVA"] == 100.0
    for row, want in zip(data["bus"], ref["bus"]):
        assert row[:2] == list(want[:2])
        assert _close(row[2:9], want[2:9], 1e-6)
        assert row[9] == 138.0 and row[10:] == list(want[10:])
    branches = {(r[0], r[1]): r for r in data["branch"]}
    assert len(branches) == 20
    for want in ref["branch"]:
        row = branches[(want[0], want[1])]
        assert _close(row[2:5], want[2:5]) and _close(row[8:11], want[8:11])
    for row, want in zip(data["gen"], ref["gen"]):
        assert _close(row[:10], want[:10])

def test_features():
    data, notes = parse_epc(_text("pslf_features.epc"))
    assert notes == [
        "PSLF data not converted (records): 2 area, 1 dc bus",
        "1 bus(es) have no valid voltage limits; using Vmin = 0.9 pu, Vmax = 1.1 pu",
        "1 line shunt(s) added to the shunt of the bus they are at",
        "1 static var device(s) held at their present admittance g + jb; "
            "their control data is not converted",
        "1 generator(s) regulate the voltage of another bus, which PYPOWER cannot do; "
            "their Vg is the voltage of their own bus in the case",
        "1 multi-section line(s) joined in series through added buses",
        "added 1 bus(es) as star points of 3-winding transformers",
        "1 transformer(s) have magnetizing admittance, which is not converted",
    ]
    bus = {r[0]: r for r in data["bus"]}
    assert sorted(bus) == [1, 2, 3, 4, 5, 6, 11, 12]
    assert [bus[n][1] for n in (1, 2, 3, 4, 5, 6)] == [3, 2, 1, 2, 4, 1]   # ty 0, 2, 1, -2, -4, 1
    assert bus[1][5] == -2.0                                            # line shunt
    assert _close(bus[3][2:6], [40 + 10*0.99 + 5*0.99**2, 10 + 2*0.99 + 0.99**2, 0.0, 5.0])
    assert bus[3][11:] == [1.1, 0.9]                                    # default limits
    assert bus[4][5] == 30.0                                            # SVD b
    assert bus[6][2:4] == [0.0, 0.0]                                    # load out of service
    assert bus[11][9] == 230.0 and bus[12][9] == 230.0                  # added buses
    gen = {r[0]: r for r in data["gen"]}
    assert gen[1][5] == 1.02                                            # vsched
    assert gen[2][5] == 1.005                                           # remote regulation: volt
    assert gen[4][6:8] == [100.0, 0]                                    # mbase 0, out of service
    branch = data["branch"]
    assert [(r[0], r[1], r[10]) for r in branch] == [(1, 11, 1), (11, 2, 1), (1, 2, 0), (2, 3, 1),
        (1, 12, 1), (4, 12, 1), (6, 12, 1)]
    f = 100/50*(220/230)**2
    assert _close(branch[3][2:4], [0.005*f, 0.05*f])
    assert _close(branch[3][5:10], [80.0, 90.0, 100.0, 1.05*220/230/0.975, 5.0])
    assert _close([r[3] for r in branch[4:]], [0.09, 0.01, 0.11])    # star impedances
    assert branch[4][5] == 200.0 and branch[5][5] == 0.0

@pytest.mark.usefixtures("pypower")
def test_ieee14_read():
    m = Model()
    notes = pslf.read(m, os.path.join(DATA, "ieee14.epc"))
    assert notes[0] == "PSLF case: IEEE 14-bus test case (PYPOWER case14) in PSLF EPC layout"
    names = list(m.objects)
    assert sum(1 for x in names if x.startswith("pp_bus_")) == 14
    assert sum(1 for x in names if x.startswith("pp_gen_")) == 5
    assert sum(1 for x in names if x.startswith("pp_branch_")) == 20
    assert not any(x.startswith("pp_gencost_") for x in names)
    assert m.get_property("pp_bus_1", "type") == "REF"
    assert m.globals.get("pypower::baseMVA") == "+100 MVA"

@pytest.mark.usefixtures("pypower")
def test_features_text_round_trip():
    m = Model()
    notes = pslf.read(m, _text("pslf_features.epc"))
    assert notes[0] == ("PSLF case: Hand-written PSLF EPC case for the tests of "
        "converters.arras.pslf")
    assert sum(1 for x in m.objects if x.startswith("pp_bus_")) == 8
    # the model writes as GLM and PY and reads back the same
    n = Model()
    glm.read(n, glm.write(m))
    assert ppcase.write(n) == ppcase.write(m)

def test_format_details():
    text = ("title\n!\ncomments\n!\nsolution parameters\n!\n"
        "bus data [2] ty vsched volt angle\n"
        '  1 "A" 10.0 : 0 1.0 1.0 0.0 1 1 1.1 0.9\n'
        '  2 "B" 10.0 : 1 1.0 /\n'
        "  0.98 -1.0 1 1 1.1 0.9\n"
        "load data [2] id\n"
        '  2 "B" 10.0 "1 " "" : 1 5.0 1.0\n'
        "end\n"
        "bus data [1]\n")                       # after end: not read
    data, notes = parse_epc(text)
    assert data["pslf_title"] == ""
    assert notes == ["the solution parameters give no system MVA base (sbase); using 100 MVA",
        "load data has 1 record(s), not 2 as its header says"]
    assert data["bus"][1][7:9] == [0.98, -1.0]                          # continuation line
    assert data["bus"][1][2:4] == [5.0, 1.0]

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="no bus data section"):
        pslf.read(Model(), "not an epc file\nat all\n")
    with pytest.raises(ModelError, match="unable to read"):
        pslf.read(Model(), str(tmp_path / "missing.epc"))
    bus = 'bus data [1]\n  1 "A" 10.0 : 0 1.0 1.0 0.0\n'
    cases = [
        (bus + 'load data [1]\n  2 "B" 10.0 "1 " "" : 1 5.0 1.0\n', "refers to bus 2"),
        (bus + 'bus data [1]\n', "more than once"),
        ('bus data [1]\n  1 "A" 10.0 0 1.0\n', "has no ':'"),
        ('bus data [1]\n  1 "A" 10.0 : 0 x 1.0\n', "'x' is not a number"),
        ('solution parameters\nsbase -5\n!\n' + bus, "not positive"),
        ('bus data [2]\n  1 "A" 10.0 : 0\n  1 "B" 10.0 : 1\n', "bus 1 is defined more than once"),
    ]
    for text, match in cases:
        with pytest.raises(ModelError, match=match):
            pslf.read(Model(), text)
