"""Tests of `converters.arras.powerfactory` and `_dgs`

The test data are DGS files of the PowSyBl PowerFactory converter tests
(`data/powerfactory/`). Two of them hold PowerFactory's own power flow
solution (`m:u`, `m:phiu` of each terminal), which the PYPOWER power flow
of the converted network is compared with (needs `pypower8`).
"""

import math
import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.powerfactory as powerfactory
from converters.arras._dgs import load_dgs, dgs_to_iidm, DgsError, _pq
from converters.arras._iidm import iidm_to_ppc
from converters.arras._test.test_powsybl import solve

DATA = os.path.join(os.path.dirname(__file__), "data", "powerfactory")

def _path(name):
    return os.path.join(DATA, name)

def _tables(name):
    with open(_path(name), encoding="utf-8") as fh:
        return load_dgs(fh.read())

def _ppc(name):
    return iidm_to_ppc(dgs_to_iidm(_tables(name))[0])[0]

def _text(*tables):
    return "\n".join(tables) + "\n"

TERMINALS = "$$ElmTerm;ID(a:40);loc_name(a:40);uknom(r)\n1;A;110\n2;B;110"
CUBICLES = "$$StaCubic;ID(a:40);fold_id(p);obj_id(p);obj_bus(i)"

@pytest.mark.parametrize("name,dv,da", [
    # a phase shifting transformer with magnetizing admittance (T model)
    ("Transformer-Phase-GB.dgs", 1e-6, 1e-5),
    # a three-winding transformer at a measured tap, two-winding
    # transformers, lines; the reference machine is not in the file
    ("ThreeMIB_T3W_phase_winding1.dgs", 3e-6, 1e-3),
])
def test_powerfactory_solution(name, dv, da):
    tables = _tables(name)
    expected = {x["loc_name"]: (x["m:u"], x["m:phiu"]) for x in tables["ElmTerm"]}
    data = iidm_to_ppc(dgs_to_iidm(tables)[0])[0]
    result = solve(data)
    pairs = [(row, expected[bus]) for row, bus in zip(result, data["bus_name"]) if bus in expected]
    assert len(pairs) == len(expected)
    (_, _, _, a0), (_, b0) = pairs[0]
    for (_, _, vm, va), (v, a) in pairs:
        assert vm == pytest.approx(v, abs=dv)
        assert va - a0 == pytest.approx(a - b0, abs=da)

def test_ieee14():
    data = _ppc("ieee14.dgs")
    assert [len(data[x]) for x in ("bus", "gen", "branch")] == [14, 5, 20]
    names = data["bus_name"]
    assert names[:3] == ["1 Bus 1", "10 Bus 10", "11 Bus 11"]
    # the reference is the regulating machine of largest active power
    assert [x[1] for x in data["bus"]].count(3) == 1
    # transformers: x on 100 MVA, ratio 134.964/138 (bus 4 to bus 7) and
    # the others
    taps = {(names[int(x[0]) - 1], names[int(x[1]) - 1]): (x[3], x[8]) for x in data["branch"] if x[8]}
    assert taps == {("4 Bus 4", "7 Bus 7"): pytest.approx((0.20912, 0.978)),
        ("4 Bus 4", "9 Bus 9"): pytest.approx((0.55618, 0.969)),
        ("5 Bus 5", "6 Bus 6"): pytest.approx((0.25202, 0.932))}
    result = solve(data)
    assert all(0.9 < x[2] < 1.1 for x in result)

def test_read():
    m = Model()
    notes = powerfactory.read(m, _path("ieee14.dgs"))
    assert notes == ["1 network(s) without a reference machine: the bus of the regulating machine "
        "of largest active power is the reference"]
    assert len([x for x in m.objects if x.startswith("pp_bus_")]) == 14
    n = Model()
    with open(_path("ieee14.dgs"), encoding="utf-8") as fh:
        powerfactory.read(n, fh.read())
    assert sorted(n.objects) == sorted(m.objects)
    o = Model()
    ca.read(o, _path("ieee14.dgs"))
    assert sorted(o.objects) == sorted(m.objects)
    assert ca.format_of("x.dgs") == "dgs"

def test_latin1(tmp_path):
    with open(_path("TwoBusesGeneratorAndShuntC.dgs"), encoding="utf-8") as fh:
        text = fh.read().replace("Busbar-A", "Sammelschiene-Ä")
    file = tmp_path / "latin1.dgs"
    file.write_bytes(text.encode("latin-1"))
    m = Model()
    powerfactory.read(m, str(file))
    assert len([x for x in m.objects if x.startswith("pp_bus_")]) == 2

def test_shunts():
    # capacitor: bcap 156.25 uS per step, 7 steps (not qcapn / ushnm^2)
    data = _ppc("TwoBusesGeneratorAndShuntC.dgs")
    assert data["bus"][0][5] == pytest.approx(7 * 156.25e-6 * 220 ** 2, rel=1e-6)
    rl = _text(TERMINALS, CUBICLES, "3;1;5;0",
        "$$ElmShnt;ID(a:40);loc_name(a:40);shtype(i);ushnm(r);qrean(r);ncapa(i)", "5;L;1;110;12,1;2",
        "$$ElmShnt;ID(a:40);loc_name(a:40);shtype(i);ushnm(r);rrea(r);xrea(r);ncapa(i)", "6;X;1;110;0;100;1")
    rl = rl.replace("3;1;5;0", "3;1;5;0\n4;1;6;0")
    network, notes = dgs_to_iidm(load_dgs(rl))
    shunts = network["substations"][0]["voltageLevels"][0]["shuntCompensators"]
    assert shunts[0]["shuntLinearModel"]["bPerSection"] == pytest.approx(-12.1 / 110 ** 2)
    assert shunts[0]["sectionCount"] == 2
    assert shunts[1]["shuntLinearModel"]["bPerSection"] == pytest.approx(-0.01)
    assert notes == []

def test_loads():
    # medium voltage loads: P and Q from the given values, less generation
    network, _ = dgs_to_iidm(_tables("MediumVoltageLoad.dgs"))
    loads = {x["id"]: (x["p0"], x["q0"]) for vl in network["substations"][0]["voltageLevels"]
        for x in vl.get("loads", [])}
    assert loads["lod_3_1"] == pytest.approx((10, 5))
    assert loads["lod_31_1"] == pytest.approx((10, math.sqrt(15 ** 2 - 10 ** 2)))
    assert loads["lod_32_1"] == pytest.approx((math.sqrt(15 ** 2 - 5 ** 2), 5))
    assert _pq("PC", 10.0, math.nan, math.nan, 0.8, 0) == pytest.approx((10, 7.5))
    assert _pq("PC", 10.0, math.nan, math.nan, 0.8, 1) == pytest.approx((10, -7.5))
    assert _pq("SC", math.nan, math.nan, 10.0, 0.6, 0) == pytest.approx((6, 8))
    assert _pq("QC", math.nan, 8.0, math.nan, 0.6, 0) == pytest.approx((6, 8))
    assert _pq("", math.nan, math.nan, math.nan, math.nan, 0) is None

def test_parser():
    tables = load_dgs(_text("$$General;ID(a:40);Descr(a:40);Val(a:40)", "1;Version;5.0",
        "$$ElmTerm;ID(a:40);loc_name(a:40);uknom(r);m:u(r);;", "2;A;110,5;1.02;;",
        "$$ElmTr2;ID(a:40);mTaps:SIZEROW(i);mTaps:SIZECOL(i);mTaps:0:0(r);mTaps:0:1(r)", "3;1;2;1,5;-2"))
    assert tables["ElmTerm"][0]["uknom"] == 110.5
    assert tables["ElmTerm"][0]["m:u"] == 1.02
    assert tables["ElmTr2"][0]["mTaps:0:1"] == -2
    with pytest.raises(DgsError, match="version 4"):
        load_dgs(_text("$$General;ID(a:40);Descr(a:40);Val(a:40)", "1;Version;4.0"))
    with pytest.raises(DgsError, match="before the first table"):
        load_dgs("1;2;3\n")
    with pytest.raises(DgsError, match="no tables"):
        load_dgs("* comment only\n")
    with pytest.raises(DgsError, match="not a number"):
        load_dgs(_text("$$ElmTerm;ID(a:40);uknom(r)", "1;abc"))
    with pytest.raises(DgsError, match="no terminals"):
        dgs_to_iidm(load_dgs(_text("$$ElmLne;ID(a:40)", "1")))

def test_notes():
    text = _text(TERMINALS, CUBICLES, "3;1;5;0", "4;2;5;1", "7;1;6;0",
        "$$ElmLne;ID(a:40);loc_name(a:40);typ_id(p);dline(r)", "5;L;8;1",
        "$$ElmSvs;ID(a:40);loc_name(a:40)", "6;SVC",
        "$$ElmSym;ID(a:40);loc_name(a:40);pgini(r);av_mode(a:6);usetp(r)", "9;G;0;constv;1")
    text = text.replace("7;1;6;0", "7;1;6;0\n10;1;9;0")
    _, notes = dgs_to_iidm(load_dgs(text))
    assert notes == ["1 line(s) without a line type (TypLne; towers and geometries are not converted) not added",
        "1 network(s) without a reference machine: the bus of the regulating machine of largest active power is the reference",
        "1 'ElmSvs' object(s) not converted"]

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="unable to read"):
        powerfactory.read(Model(), str(tmp_path / "missing.dgs"))
    with pytest.raises(ModelError, match="invalid DGS data"):
        powerfactory.read(Model(), "$$ElmLne;ID(a:40)\n1\n")
    with pytest.raises(ModelError, match="no ratings"):
        powerfactory.read(Model(), _text(TERMINALS, CUBICLES, "3;1;5;0", "4;2;5;1",
            "$$ElmTr2;ID(a:40);loc_name(a:40);typ_id(p)", "5;T;6",
            "$$TypTr2;ID(a:40);loc_name(a:40);strn(r)", "6;TT;0"))
