"""Tests of `converters.arras.powerworld` (need `module pypower`)"""

import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.powerworld as powerworld
import converters.arras.ppcase as ppcase
import converters.arras.glm as glm
from converters.arras import _pypower

DATA = os.path.join(os.path.dirname(__file__), "data")

def _floats(table):
    """Rows of a table as one list of floats, with the row lengths (pytest.approx
    does not compare nested lists)"""
    return [len(row) for row in table] + [float(x) for row in table for x in row]

@pytest.mark.usefixtures("pypower")
def test_ieee14():
    m = Model()
    notes = powerworld.read(m, os.path.join(DATA, "IEEE_14_bus.aux"))
    assert notes == ["PowerWorld AUX, legacy DATA sections",
        "PowerWorld data not converted (records): 1 Area, 1 Zone"]
    names = list(m.objects)
    assert sum(1 for x in names if x.startswith("pp_bus_")) == 14
    assert sum(1 for x in names if x.startswith("pp_gen_")) == 5
    assert sum(1 for x in names if x.startswith("pp_branch_")) == 20
    assert not any(x.startswith("pp_gencost_") for x in names)
    assert m.get_property("pp_bus_1", "type") == "REF"
    assert m.globals.get("pypower::baseMVA") == "+100 MVA"
    # the same tables as PYPOWER case14.py, from which the file was written,
    # except the bus base voltage (0 in case14.py, 138 kV in the file)
    n = Model()
    ppcase.read(n, os.path.join(DATA, "case14.py"))
    got, want = _pypower.to_ppc(m), _pypower.to_ppc(n)
    for row in want["bus"]:
        row[9] = 138.0
    for table in ("bus", "gen", "branch"):
        assert _floats(got[table]) == pytest.approx(_floats(want[table])), table

@pytest.mark.usefixtures("pypower")
def test_concise_text():
    with open(os.path.join(DATA, "powerworld_concise.aux"), encoding="utf-8") as fh:
        text = fh.read()
    m = Model()
    notes = powerworld.read(m, text)
    assert notes[0] == "PowerWorld AUX, concise DATA sections"
    assert "PowerWorld data not converted (records): 1 3WXFormer" in notes
    assert "1 SCRIPT section(s) not run" in notes
    assert any(x.startswith("1 bus(es) have no voltage limits") for x in notes)
    assert any(x.startswith("1 generator(s) regulate the voltage of another bus") for x in notes)
    assert any(x.startswith("1 in-service generator(s) have AVR off") for x in notes)
    assert any(x.startswith("1 branch(es) have no impedance") for x in notes)
    case = _pypower.to_ppc(m)
    assert float(case["baseMVA"]) == 50
    assert _floats(case["bus"]) == pytest.approx(_floats([
        # bus 1: slack; half of the line conductance 0.002 pu x 50 MVA
        [1, 3, 0, 0, 0.05, 0, 1, 1.02, 0, 138, 1, 1.05, 0.95],
        # bus 2: loads 10 + 2 x 1.0 + 3 x 1.0^2 MW and 4 + 1 + 2 Mvar (load 2 is open);
        # Gs 1.5 + 0.5 (shunt injection -0.5 MW) + 0.05; Bs -3
        [2, 1, 15, 7, 2.05, -3, 1, 1.0, -2.5, 138, 2, 1.06, 0.94],
        # bus 3: load 5 + 1 x 0.99 MW (record on two lines); closed shunt 12 Mvar
        [3, 1, 5.99, 1, 0, 12, 1, 0.99, -5, 13.8, 2, 1.07, 0.93],
        # bus 4: PV (generator with AVR); no limits; "same" and "" NomG, NomB
        [4, 2, 0, 0, 0, 0, 2, 1.01, -4, 13.8, 2, 1.1, 0.9],
    ]))
    gen = _floats([row[:10] for row in case["gen"]])
    assert gen == pytest.approx(_floats([
        # MVABase "same": the system MVA base; the SUBDATA block is skipped
        [1, 20, 5, 30, -30, 1.02, 50, 1, 50, 0],
        # regulates bus 3: Vg is the voltage of bus 4 in the case
        [4, 8, 2, 10, -10, 1.01, 25, 1, 10, 0],
        [4, 2, 1, 1, 1, 1.0, 25, 1, 5, 0],
    ]))
    assert _floats(case["branch"]) == pytest.approx(_floats([
        [1, 2, 0.01, 0.1, 0.02, 100, 120, 150, 0, 0, 1, -360, 360],
        # open breaker with no impedance
        [1, 2, 0, 0.0001, 0, 0, 0, 0, 0, 0, 0, -360, 360],
        # transformer base 100 MVA: z x 50/100; tap 1.025 (kV bases are the bus kV)
        [2, 3, 0.0025, 0.04, 0, 60, 0, 0, 1.025, 0, 1, -360, 360],
        # transformer base 25 MVA: z x 50/25; tap 1.0 x 13.2/13.8 on the from side
        [3, 4, 0, 0.2, 0, 30, 0, 0, 13.2 / 13.8, -5, 1, -360, 360],
    ]))
    # the model writes as GLM and PY and reads back the same
    n = Model()
    glm.read(n, glm.write(m))
    assert ppcase.write(n) == ppcase.write(m)

@pytest.mark.usefixtures("pypower")
def test_read_by_extension():
    m = Model()
    notes = ca.read(m, os.path.join(DATA, "IEEE_14_bus.aux"))
    assert notes[0] == "PowerWorld AUX, legacy DATA sections"
    assert ca.format_of("case.AUX") == "aux"

BUS = 'DATA (BUS, [BusNum, BusPUVolt])\n{\n1 1.0\n}\n'

@pytest.mark.parametrize("text,message", [
    ("not an aux file\nat all\n", "is not a DATA or SCRIPT section header"),
    ("DATA (BUS, [BusNum])\n{\n1\n", "has no closing"),
    ("DATA (AREA, [AreaNum])\n{\n1\n}\n", "the file has no bus data"),
    ("DATA (BUS, [BusNum, BusPUVolt])\n{\n1 1.0 2\n}\n", "3 values for the 2 fields"),
    ("DATA (BUS, [BusNum, BusPUVolt])\n{\n1\n}\n", "1 values for the 2 fields"),
    ("DATA (BUS, [BusNum, BusPUVolt])\n{\n1 high\n}\n", "'high' is not a number"),
    (BUS + 'DATA (LOAD, [BusName_NomVolt, LoadID, LoadSMW])\n{\n"A_138" "1" 5\n}\n',
        "files keyed by bus name are not read"),
    (BUS + 'DATA (GEN, [BusNum, GenID, GenMW])\n{\n2 "1" 5\n}\n', "refers to bus 2"),
    (BUS + 'DATA (GEN, [BusNum, GenID, GenStatus])\n{\n1 "1" "Maybe"\n}\n',
        "is not a status"),
])
def test_errors(text, message):
    with pytest.raises(ModelError, match="invalid PowerWorld auxiliary file"):
        powerworld.read(Model(), text)
    with pytest.raises(ModelError, match=message):
        powerworld.read(Model(), text)

def test_missing_file(tmp_path):
    with pytest.raises(ModelError, match="unable to read"):
        powerworld.read(Model(), str(tmp_path / "missing.aux"))
