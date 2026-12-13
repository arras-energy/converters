"""Tests of `converters.arras.pgm` and `_pgm` (need `module pypower`)

The power flow test also needs `pypower8` (an `arras-pypower`
requirement): it solves the PYPOWER case of the network of
`data/make_pgm.py` and compares the node voltages with
power-grid-model's symmetric Newton-Raphson power flow
(`data/pgm_results.json`).
"""

import json
import math
import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.pgm as pgm
from converters.arras import _pypower
from converters.arras._pgm import parse_pgm, load_pgm, PgmError

DATA = os.path.join(os.path.dirname(__file__), "data")

def _path(name):
    return os.path.join(DATA, name)

def _text(name):
    with open(_path(name), encoding="utf-8") as fh:
        return fh.read()

@pytest.mark.parametrize("name", ["pgm_network.json", "pgm_compact.json"])
def test_power_flow(name):
    np = pytest.importorskip("numpy")
    runpf = pytest.importorskip("pypower8.runpf").runpf
    ppoption = pytest.importorskip("pypower8.ppoption").ppoption
    data, notes = parse_pgm(_text(name))
    assert notes == ["1 asymmetric load(s) and generator(s) converted as symmetric (the sum of their phases)"]
    case = {"version": "2", "baseMVA": data["baseMVA"],
        **{x: np.array(data[x], float) for x in ("bus", "gen", "branch")}}
    result, success = runpf(case, ppoption(VERBOSE=0, OUT_ALL=0, PF_TOL=1e-12))
    assert success
    expected = json.loads(_text("pgm_results.json"))
    index = {name: n for n, name in enumerate(data["bus_name"])}
    index["8"] = index["5"]   # node 8 is joined to node 5 by a link
    for node, (vm, va) in expected.items():
        assert result["bus"][index[node], 7] == pytest.approx(vm, abs=1e-9), node
        assert result["bus"][index[node], 8] == pytest.approx(va, abs=1e-7), node

def test_tables():
    data, _ = parse_pgm(_text("pgm_network.json"))
    # 8 nodes (2 joined by a link), the source's internal bus, a star bus
    assert len(data["bus"]) == 9 and data["bus_name"][-2:] == ["10_source", "22_star"]
    assert data["bus"][7][1] == 3 and data["gen"][0][5] == 1.02
    assert data["bus"][7][8] == pytest.approx(math.degrees(0.1))
    # line 1-2: ohms over the base impedance at 110 kV, c1 as susceptance
    zb = 110e3 ** 2 / 100e6
    line = [x for x in data["branch"] if x[:2] == [1, 2]][0]
    assert line[2:5] == pytest.approx([2 / zb, 8 / zb, 2 * math.pi * 50 * 2e-7 * zb])
    assert line[5] == pytest.approx(math.sqrt(3) * 110e3 * 500 / 1e6)
    # transformer 2-3: tap +2 on the from side, clock 5
    tr = [x for x in data["branch"] if x[:2] == [2, 3]][0]
    assert tr[8] == pytest.approx((112750 / 10750) / (110 / 10.5)) and tr[9] == 150
    # constant impedance load: a shunt at 1 pu, with half the magnetizing
    # conductance of transformer 5-6 (tap -1 on the to side); shunt 3:
    # S times V^2
    assert data["bus"][5][4:6] == pytest.approx([0.5 + 2e3 / 2 / 410 ** 2 * 400 ** 2 / 1e6, -0.2])
    assert data["bus"][2][5] == pytest.approx(5e-3 * 10.5e3 ** 2 / 1e6)
    # load 4 and generator 5 (with load 18) as constant power
    assert data["bus"][3][2:4] == [3.0, 1.0]
    assert data["bus"][4][2:4] == pytest.approx([1 - 0.8, -0.3 - 0.1])

def test_layouts():
    rows, compact = load_pgm(_text("pgm_network.json")), load_pgm(_text("pgm_compact.json"))
    assert rows.keys() == compact.keys()
    for kind, table in rows.items():
        for a, b in zip(table, compact[kind]):
            assert {k: v for k, v in a.items()} == {k: v for k, v in b.items() if k in a}, kind

def test_notes():
    text = json.dumps({"version": "1.0", "type": "input", "is_batch": False, "attributes": {}, "data": {
        "node": [{"id": 1, "u_rated": 10e3}, {"id": 2, "u_rated": 10e3}],
        "source": [{"id": 3, "node": 1, "status": 1, "u_ref": 1.0}, {"id": 4, "node": 2, "status": 1, "u_ref": 1.0}],
        "line": [{"id": 5, "from_node": 1, "to_node": 2, "from_status": 1, "to_status": 0, "r1": 1, "x1": 1, "c1": 0, "tan1": 0}],
        "sym_load": [{"id": 6, "node": 2, "status": 1, "type": 2, "p_specified": 1e6, "q_specified": 0}],
        "transformer_tap_regulator": [{"id": 7, "regulated_object": 9, "status": 1}],
        "sym_power_sensor": [{"id": 8}], "fault": [{"id": 10}]}})
    data, notes = parse_pgm(text)
    assert notes == ["1 source(s) other than the first converted as voltage regulating generators (no fixed angle)",
        "1 constant current load(s) and generator(s) converted as constant power",
        "1 line(s) open at one or both ends out of service",
        "1 'sym_power_sensor' component(s) not converted", "1 'fault' component(s) not converted"]
    assert data["branch"][-1][10] == 0

@pytest.mark.usefixtures("pypower")
def test_read(tmp_path):
    m = Model()
    assert len(pgm.read(m, _path("pgm_network.json"))) == 1
    # source, 3 lines, 2 transformers, 3 three-winding transformer legs
    assert len([x for x in m.objects if x.startswith("pp_branch_")]) == 9
    # `.json` files of power-grid-model are found by their content
    path = tmp_path / "net.json"
    path.write_text(_text("pgm_compact.json"), encoding="utf-8")
    n = Model()
    assert ca.read(n, str(path)) == pgm.read(Model(), _path("pgm_compact.json"))
    assert len(_pypower.to_ppc(n)["bus"]) == 9
    assert pgm.is_pgm(_text("pgm_network.json")) and not pgm.is_pgm('{"objects": {}}')

def test_errors():
    with pytest.raises(ModelError, match="unable to read"):
        pgm.read(Model(), "no-such-file.json")
    with pytest.raises(ModelError, match="not JSON"):
        pgm.read(Model(), "{x")
    with pytest.raises(ModelError, match="not power-grid-model input data"):
        pgm.read(Model(), '{"type": "update", "data": {}}')
    with pytest.raises(ModelError, match="batch data cannot be read"):
        pgm.read(Model(), '{"type": "input", "is_batch": true, "data": {}}')
    with pytest.raises(ModelError, match="has no nodes"):
        pgm.read(Model(), '{"type": "input", "data": {}}')
    with pytest.raises(ModelError, match="has rows but no attributes"):
        pgm.read(Model(), '{"type": "input", "data": {"node": [[1, 10000]]}}')
    with pytest.raises(ModelError, match="no source in service"):
        pgm.read(Model(), '{"type": "input", "data": {"node": [{"id": 1, "u_rated": 1}]}}')
    with pytest.raises(PgmError, match="2 is not a node"):
        parse_pgm('{"type": "input", "data": {"node": [{"id": 1, "u_rated": 1}], '
            '"source": [{"id": 3, "node": 2}]}}')
    with pytest.raises(PgmError, match="node 1 has no rated voltage"):
        parse_pgm('{"type": "input", "data": {"node": [{"id": 1}]}}')
