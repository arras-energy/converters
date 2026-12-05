"""Tests of `converters.arras.ppcase` (need `module pypower`)"""

import os

import pytest

from arras.model import Model, ModelError

import converters.arras.ppcase as ppcase
import converters.arras.glm as glm
from converters.arras import _pypower

DATA = os.path.join(os.path.dirname(__file__), "data")

CASE = '''
def case3():
    ppc = {"version": '2'}
    ppc["baseMVA"] = 100.0
    ppc["bus"] = [
        [1, 3, 0, 0, 0, 0, 1, 1.0, 0, 230, 1, 1.1, 0.9],
        [2, 2, 50, 10, 0, 0, 1, 1.0, 0, 230, 1, 1.1, 0.9],
        [3, 1, 100, 20, 0, 0, 2, 1.0, 0, 230, 1, 1.1, 0.9],
    ]
    ppc["gen"] = [
        [1, 0, 0, 300, -300, 1.0, 100, 1, 250, 10, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        [2, 50, 0, 300, -300, 1.0, 100, 0, 250, 10, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    ]
    ppc["branch"] = [
        [1, 2, 0.01, 0.1, 0.02, 250, 250, 250, 0, 0, 1, -360, 360],
        [2, 3, 0.01, 0.1, 0.02, 0, 0, 0, 0.98, 1.5, 0, -360, 360],
    ]
    ppc["gencost"] = [
        [2, 0, 0, 3, 0.01, 20, 0],
        [1, 100, 50, 2, 0, 0, 100, 2000],
    ]
    ppc["dcline"] = [
        [1, 3, 1, 10, 9.8, 0, 0, 1.01, 1.0, 1, 50, -10, 10, 0, 0, 0, 0.02],
    ]
    ppc["areas"] = [[1, 1], [2, 3]]
    return ppc
'''

def _floats(table):
    """Rows as floats, padded with zeros to the longest row (as PYPOWER pads cost rows)"""
    width = max(len(row) for row in table)
    return [[float(x) for x in row] + [0.0] * (width - len(row)) for row in table]

@pytest.mark.usefixtures("pypower")
def test_read_case14():
    m = Model()
    assert ppcase.read(m, os.path.join(DATA, "case14.py")) == []
    names = list(m.objects)
    assert sum(1 for x in names if x.startswith("pp_bus_")) == 14
    assert sum(1 for x in names if x.startswith("pp_gen_")) == 5
    assert sum(1 for x in names if x.startswith("pp_branch_")) == 20
    assert sum(1 for x in names if x.startswith("pp_gencost_")) == 5
    assert m.get_property("pp_bus_1", "type") == "REF"
    assert m.get_property("pp_bus_2", "Pd") == "21.7 MW"
    assert m.get_property("pp_gen_2", "parent") == "pp_bus_2"
    assert m.get_property("pp_branch_1", "from") == "pp_bus_1"
    assert m.get_property("pp_gencost_1", "parent") == "pp_gen_1"
    assert m.get_property("pp_gencost_1", "model") == "POLYNOMIAL"
    assert m.globals.get("pypower::baseMVA") == "+100 MVA"

@pytest.mark.usefixtures("pypower")
def test_round_trip_case14(tmp_path):
    m = Model()
    ppcase.read(m, os.path.join(DATA, "case14.py"))
    path = tmp_path / "copy14.py"
    text = ppcase.write(m, str(path))
    assert path.read_text(encoding="utf-8") == text
    assert "def copy14():" in text
    with open(os.path.join(DATA, "case14.py"), encoding="utf-8") as fh:
        before = _pypower.parse_py(fh.read(), "case14")
    after = _pypower.parse_py(text, "copy14")
    for table in ("bus", "gen", "branch", "gencost"):
        assert _floats(after[table]) == _floats(before[table]), table
    assert after["baseMVA"] == before["baseMVA"]

@pytest.mark.usefixtures("pypower")
def test_round_trip_all_tables():
    m = Model()
    notes = ppcase.read(m, CASE)
    assert notes == ["'areas' data not added: module pypower has no class for it"]
    assert m.get_property("pp_gen_2", "status") == "OUT_OF_SERVICE"
    assert m.get_property("pp_branch_2", "status") == "OUT"
    assert m.get_property("pp_gencost_2", "costs") == "0,0,100,2000"
    assert m.get_property("pp_dcline_1", "Sfrom") == "10+9.8j MVA"
    before = _pypower.parse_py(CASE, "case3")
    after = _pypower.parse_py(ppcase.write(m), "case")
    for table in ("bus", "gen", "branch", "gencost", "dcline"):
        assert _floats(after[table]) == _floats(before[table]), table
    # through GLM and back
    n = Model()
    glm.read(n, glm.write(m))
    assert ppcase.write(n) == ppcase.write(m)

@pytest.mark.usefixtures("pypower")
def test_to_ppc_fills_bus_numbers():
    m = Model()
    glm.read(m, """
module pypower;
object pypower.bus { name b7; bus_i 7; type REF; }
object pypower.bus { name b9; bus_i 9; type PQ; Pd 10 MW; }
object pypower.gen { name g; parent b7; Pg 10 MW; }
object pypower.branch { name l; from b7; to b9; x 0.1 pu.Ohm; }
object pypower.gencost { parent g; model POLYNOMIAL; costs "1,2"; }
""")
    data = _pypower.to_ppc(m)
    assert data["gen"][0][0] == 7
    assert data["branch"][0][:2] == [7, 9]
    assert data["gencost"] == [[2, 0.0, 0.0, 2, 1.0, 2.0]]

def test_file_is_not_run(tmp_path):
    marker = tmp_path / "ran"
    text = f"import os\nos.system('touch {marker}')\n" + CASE
    assert _pypower.parse_py(text, "case3")["baseMVA"] == 100.0
    assert not marker.exists()

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="no PYPOWER case"):
        _pypower.parse_py("x = 1\n", "case")
    with pytest.raises(ModelError, match="invalid Python"):
        _pypower.parse_py("def (:\n", "case")
    with pytest.raises(ModelError, match="unable to read"):
        ppcase.read(Model(), str(tmp_path / "missing.py"))
    with pytest.raises(ModelError, match="no pypower.bus objects"):
        ppcase.write(Model())
    with pytest.raises(ModelError, match="has no 'bus'"):
        _pypower.from_ppc(Model(), {"baseMVA": 100, "gen": [], "branch": []})
