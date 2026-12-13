"""Tests of `converters.arras.powsybl` and `_iidm` (need `module pypower`)

The power flow tests also need `pypower8` (an `arras-pypower`
requirement): they solve the PYPOWER case of each network, with each DC
line as a pair of generators, and compare the bus voltages with the
OpenLoadFlow results that `data/make_iidm.py` wrote into the file.
"""

import json
import math
import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.powsybl as powsybl
import converters.arras.glm as glm
from converters.arras import _pypower
from converters.arras._iidm import load_iidm, iidm_to_ppc, IidmError

DATA = os.path.join(os.path.dirname(__file__), "data")

def _path(name):
    return os.path.join(DATA, name)

def _ppc(name):
    with open(_path(name), encoding="utf-8") as fh:
        return iidm_to_ppc(load_iidm(fh.read()))

def solve(data):
    """PYPOWER power flow of a case dict: bus rows `[bus_i, type, Vm, Va]`"""
    np = pytest.importorskip("numpy")
    runpf = pytest.importorskip("pypower8.runpf").runpf
    ppoption = pytest.importorskip("pypower8.ppoption").ppoption
    bus = np.array(data["bus"], float)
    gen = [list(x) for x in data["gen"]]
    for row in data.get("dcline", []):
        for number, pg, q, qmin, qmax, vg in ((row[0], -row[3], row[5], row[11], row[12], row[7]),
                (row[1], row[4], row[6], row[13], row[14], row[8])):
            local = [g[5] for g in data["gen"] if g[0] == number and g[7]]
            if local and bus[int(number)-1, 1] != 1:
                vg = local[0]
            elif qmin != qmax and bus[int(number)-1, 1] == 1:
                bus[int(number)-1, 1] = 2
            gen.append([number, pg, q, qmax, qmin, vg, 100, 1, 9999, -9999] + [0] * 11)
    case = {"version": "2", "baseMVA": data["baseMVA"], "bus": bus, "gen": np.array(gen, float),
        "branch": np.array(data["branch"], float)}
    result, success = runpf(case, ppoption(VERBOSE=0, OUT_ALL=0, PF_TOL=1e-10))
    assert success
    return result["bus"][:, [0, 1, 7, 8]]

@pytest.mark.parametrize("name,dv,da", [
    ("ieee14.xiidm", 1e-6, 1e-5),
    ("eurostag_tie_lines.xiidm", 2e-6, 2e-5),
    ("eurostag_v1_0.xiidm", 2e-6, 2e-5),
    ("iidm_elements.xiidm", 2e-6, 2e-5),
    ("micro_grid_be.xiidm", 2e-6, 2e-5),
    # the OpenLoadFlow slack bus of the island of S2VL1 has no regulating
    # generator: the angles of that island differ by the slack mismatch
    ("four_substations.jiidm", 2e-6, 0.01),
])
def test_power_flow(name, dv, da):
    data, _ = _ppc(name)
    with open(_path(name), encoding="utf-8") as fh:
        stars = {tr["id"] for sub in load_iidm(fh.read()).get("substations", [])
            for tr in sub.get("threeWindingsTransformers", [])}
    result = solve(data)
    compared = 0
    for row, bus_name, (_, kind, vm, va) in zip(data["bus"], data["bus_name"], result):
        if kind == 4 or (row[7] == 1 and row[8] == 0) or bus_name in stars:
            continue   # not solved, or no voltage in the file
        compared += 1
        assert vm == pytest.approx(row[7], abs=dv), row[0]
        assert va == pytest.approx(row[8], abs=da), row[0]
    assert compared >= 4

def test_ieee14():
    data, notes = _ppc("ieee14.xiidm")
    assert notes == []
    assert [len(data[x]) for x in ("bus", "gen", "branch")] == [14, 5, 20]
    assert [x[1] for x in data["bus"]][:3] == [3, 2, 2]
    # buses are numbered in file order: IEEE bus 9 (12 kV) is bus 6
    assert data["bus"][5][2:4] == [29.5, 16.6]
    assert data["bus"][5][9] == 12
    # line 1-2: ohms over the base impedance, equal end susceptances
    line = [x for x in data["branch"] if x[:2] == [1, 2]][0]
    assert line[2:5] == pytest.approx([0.01938, 0.05917, 0.0528], rel=1e-6)
    assert line[8] == 0
    # Double.MAX_VALUE reactive limits are infinite
    assert data["gen"][0][:6] == pytest.approx([1, 232.4, -16.9, math.inf, -math.inf, 1.06])

def test_elements():
    data, notes = _ppc("iidm_elements.xiidm")
    assert notes == ["1 disconnected injection(s) not added",
        "1 regulating tap changer(s) fixed at their current step"]
    buses = data["bus"]
    # NGEN, NHV1, NHV2 (with NHV3 through the closed switch), NLOAD,
    # NLOAD2 (open switch), NTER, the dangling line boundary bus, the
    # three-winding transformer star bus
    assert len(buses) == 8
    assert [x[9] for x in buses] == [24, 380, 380, 150, 150, 20, 380, 400]
    nload = buses[3]
    # LOAD 600 + 10 (LOAD_OFF disconnected), battery 20 MW and 3 MVAr
    # injected, reactive power target of the SVC -15 MVAr (load sign)
    assert nload[2:4] == pytest.approx([600 + 10 - 20, 200 + 5 - 3 - 15])
    # non-linear shunt with 2 sections in service: the second section's
    # accumulated values; the three-winding transformer's magnetizing
    # admittance at side 1, over the ratio squared
    zb0 = 400 ** 2 / 100
    ratio = 400 / (400 / 400 * 380)
    assert buses[2][4] == pytest.approx(1e-6 * 380 ** 2 + 1e-7 * zb0 / ratio ** 2 * 100, rel=1e-9)
    assert buses[2][5] == pytest.approx(2e-4 * 380 ** 2 - 2e-6 * zb0 / ratio ** 2 * 100, rel=1e-9)
    # dangling line: p0, q0 at the boundary bus, g, b at the network bus
    assert buses[6][2:4] == [30, 10]
    assert buses[1][4:6] == pytest.approx([1e-6 * 380 ** 2, 1e-5 * 380 ** 2])
    # three-winding transformer: one branch from each winding to the star
    # bus at ratedU0, impedance at ratedU0, ratio Vn0 / (rho Vn)
    legs = [x for x in data["branch"] if x[1] == 8]
    assert [x[0] for x in legs] == [3, 5, 6]
    assert legs[2][2:4] == pytest.approx([0.5 / zb0, 30 / zb0])
    assert legs[2][8] == pytest.approx(400 / (400 / 21 * 20))
    # the slack terminal (GEN) is at bus 1
    assert buses[0][1] == 3

def test_node_breaker_and_hvdc():
    data, notes = _ppc("four_substations.jiidm")
    assert "6 reactive capability curve(s) replaced by their extreme limits" in notes
    assert len(data["bus"]) == 5
    # the phase tap changer at tap 15: shift = -alpha, ratio Vn2 / (rho Vn1)
    twt = data["branch"][0]
    assert twt[8] == pytest.approx(400 / (400 / 225 * 1.0 * 225))
    assert twt[9] == pytest.approx(2.7)
    # VSC line: rectifier VSC1 (10 MW), losses 1.1 % at each station and
    # R I^2 on the DC line; VSC1 regulates voltage, VSC2 holds 120 MVAr
    vsc, lcc = data["dcline"]
    pdc = 10 * (1 - 0.011)
    pt = (pdc - 1.0 * (pdc / 400) ** 2) * (1 - 0.011)
    assert vsc[3:5] == pytest.approx([10, pt])
    assert vsc[11:15] == pytest.approx([-550, 570, 120, 120])
    assert vsc[6] == pytest.approx(120)
    # LCC: reactive consumption from the power factor 0.6
    assert lcc[5] == pytest.approx(-80 * math.tan(math.acos(0.6)))
    # SVC in voltage mode: a generator with limits b * Vn^2
    svc = [x for x in data["gen"] if x[3] == pytest.approx(0.05 * 400 ** 2)]
    assert len(svc) == 1 and svc[0][4] == pytest.approx(-0.05 * 400 ** 2)

def test_json_same_as_xml():
    with open(_path("eurostag_tie_lines.xiidm"), encoding="utf-8") as fh:
        xml = load_iidm(fh.read())
    assert xml["version"] == "1.18"
    # the XML layout is the JSON layout
    text = json.dumps(xml)
    assert iidm_to_ppc(load_iidm(text)) == iidm_to_ppc(xml)
    sub = xml["substations"][0]
    assert sub["voltageLevels"][0]["busBreakerTopology"]["buses"][0]["id"] == "NGEN"
    assert sub["twoWindingsTransformers"][0]["id"] == "NGEN_NHV1"
    assert xml["tieLines"][0]["boundaryLineId1"] == "NHV1_XNODE1"

def test_version_1_0():
    ours, _ = _ppc("eurostag_v1_0.xiidm")
    with open(_path("eurostag_v1_0.xiidm"), encoding="utf-8") as fh:
        assert load_iidm(fh.read())["version"] == "1.0"
    # targetV and voltageRegulatorOn of IIDM 1.0
    assert ours["gen"][0][5] == pytest.approx(24.5 / 24)
    assert ours["bus"][0][1] == 3

def test_remote_regulation():
    data, notes = _ppc("micro_grid_be.xiidm")
    assert "1 remote voltage regulation(s) made local (at the remote target in pu)" in notes
    assert len(data["bus"]) == 12

def test_islands():
    text = """<iidm:network xmlns:iidm="http://www.powsybl.org/schema/iidm/1_18" id="n">
<iidm:substation id="S">
  <iidm:voltageLevel id="V" nominalV="100" topologyKind="BUS_BREAKER">
    <iidm:busBreakerTopology><iidm:bus id="A"/><iidm:bus id="B"/><iidm:bus id="C"/></iidm:busBreakerTopology>
    <iidm:generator id="G" minP="0" maxP="10" targetP="5" localTargetV="102" bus="A">
      <iidm:voltageRegulation mode="VOLTAGE" regulating="true"/>
    </iidm:generator>
    <iidm:generator id="H" minP="0" maxP="10" targetP="5" localTargetQ="1" bus="C">
      <iidm:voltageRegulation mode="VOLTAGE" regulating="false"/>
    </iidm:generator>
    <iidm:load id="L" p0="5" q0="1" bus="B"/>
  </iidm:voltageLevel>
</iidm:substation>
<iidm:line id="AB" r="1" x="10" voltageLevelId1="V" bus1="A" voltageLevelId2="V" bus2="B"/>
<iidm:line id="BC" r="1" x="10" voltageLevelId1="V" connectableBus1="B" voltageLevelId2="V" connectableBus2="C"/>
</iidm:network>"""
    data, notes = iidm_to_ppc(load_iidm(text))
    assert [x[1] for x in data["bus"]] == [3, 1, 4]
    assert data["gen"][0][5] == pytest.approx(1.02)
    assert data["gen"][1][7] == 0
    assert notes == ["no slack terminal: the bus of the largest regulating generator of each island is the reference",
        "1 bus(es) in islands without a voltage regulating generator not solved (type 4)",
        "1 disconnected branch(es) not added"]

@pytest.mark.usefixtures("pypower")
def test_read():
    m = Model()
    assert powsybl.read(m, _path("ieee14.xiidm")) == []
    assert len([x for x in m.objects if x.startswith("pp_bus_")]) == 14
    assert m.get_property("pp_gen_1", "parent") == "pp_bus_1"
    n = Model()
    notes = ca.read(n, _path("four_substations.jiidm"))
    assert len([x for x in n.objects if x.startswith("pp_dcline_")]) == 2
    assert notes[0] == "6 reactive capability curve(s) replaced by their extreme limits"
    # round trip through GLM
    g = Model()
    glm.read(g, glm.write(n))
    for a, b in zip(_pypower.to_ppc(g)["dcline"], _pypower.to_ppc(n)["dcline"]):
        assert a == pytest.approx(b)

@pytest.mark.usefixtures("pypower")
def test_formats(tmp_path):
    assert ca.format_of("a.xiidm") == "xiidm"
    assert ca.format_of("a.iidm") == "iidm"
    assert ca.format_of("a.jiidm") == "jiidm"
    path = tmp_path / "copy.iidm"
    path.write_text(open(_path("ieee14.xiidm"), encoding="utf-8").read(), encoding="utf-8")
    m = Model()
    assert ca.read(m, str(path)) == []
    with pytest.raises(ModelError, match="format 'jiidm' cannot be written"):
        ca.write(m, str(tmp_path / "a.jiidm"))

def test_errors():
    with pytest.raises(ModelError, match="unable to read"):
        powsybl.read(Model(), "no-such-file.xiidm")
    with pytest.raises(ModelError, match="invalid IIDM network: not XML"):
        powsybl.read(Model(), "<iidm:network")
    with pytest.raises(ModelError, match="root element is 'case', not 'network'"):
        powsybl.read(Model(), "<case/>")
    with pytest.raises(ModelError, match="not an IIDM network"):
        powsybl.read(Model(), '{"a": 1}')
    with pytest.raises(ModelError, match="network has no AC buses"):
        powsybl.read(Model(), '<network id="x"/>')
    with pytest.raises(IidmError, match="'V' has no nominal voltage"):
        iidm_to_ppc(load_iidm('<network><substation id="S"><voltageLevel id="V" topologyKind="BUS_BREAKER">'
            '<busBreakerTopology><bus id="A"/></busBreakerTopology></voltageLevel></substation></network>'))
    with pytest.raises(IidmError, match="undefined converter station"):
        iidm_to_ppc(load_iidm('{"version": "1.18", "substations": [{"id": "S", "voltageLevels": [{"id": "V", '
            '"nominalV": 1, "topologyKind": "BUS_BREAKER", "busBreakerTopology": {"buses": [{"id": "A"}]}}]}], '
            '"hvdcLines": [{"id": "H", "converterStation1": "X", "converterStation2": "Y"}]}'))
