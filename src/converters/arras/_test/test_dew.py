"""Tests of `converters.arras.dew` and `_dew` (`read()` tests need `module powerflow`)

`data/ieee13.dew` is the IEEE 13-node test feeder written as a DEW model
for these tests; `data/ieee13.xlsx` is the DEW equipment database of NREL
DiTTo, whose rows the model refers to (`data/README.md`). The small
models of the topology and error tests are written by `_model()`.
"""
# pylint: disable=missing-function-docstring,redefined-outer-name,unused-argument,line-too-long,consider-using-from-import
# pylint: disable=too-many-arguments,too-many-positional-arguments,wrong-import-order

import os
import re
import shutil
import tempfile
from collections import Counter

import pytest

from arras.model import Model, ModelError
from arras.runner import Runner

import converters.arras as ca
import converters.arras.dew as dew
from converters.arras._dew import read_components, read_database, build, DewError
from test_cyme import IEEE13_VOLTAGES

DATA = os.path.join(os.path.dirname(__file__), "data")
IEEE13 = os.path.join(DATA, "ieee13.dew")
DATABASE = os.path.join(DATA, "ieee13.xlsx")

@pytest.fixture(scope="module")
def database():
    return read_database(DATABASE)

@pytest.fixture(scope="module")
def ieee13(database):
    return build(read_components(IEEE13), database)

def _by_name(objects):
    return {x["name"]: x for x in objects}

#
# Small models
#
def _cmp(ident, cclass, ctype, row, phases, feeder):
    f = ["0"] * 36
    f[1], f[5], f[6], f[7], f[18], f[32] = str(ident), str(ctype), str(row), str(phases), str(cclass), str(feeder)
    return "$CMP, " + ", ".join(f[1:]) + ","

def _rec(tag, values, n=12):
    f = ["0"] * max(n, max(values) + 2)
    for k, v in values.items():
        f[k] = str(v)
    return f"{tag}, " + ", ".join(f[1:]) + ","

class _Model:
    """Writes a DEW model, one component at a time"""

    def __init__(self):
        self.lines = []
        self.substation(1, "S", 16, 7, -1)     # 4.16 kV

    def comp(self, ident, name, cclass, ctype, row, phases, feeder, *records):
        self.lines += [_cmp(ident, cclass, ctype, row, phases, feeder), f'$CMPNAM, "{name}",', *records, "$CMP_NEWDATA1,"]
        return self

    def substation(self, ident, name, row, phases, feeder):
        return self.comp(ident, name, 1032, 1, row, phases, feeder)

    def node(self, ident, name, feeder):
        return self.comp(ident, name, 513, 0, 0, 7, feeder)

    def line(self, ident, name, feeder, phases=7, ctype=36, spacing=50, positions=(0, 1, 2), cond=64, neutral=130, kft=1.0):
        p = {9: -1, 10: -1, 11: -1}
        for k, v in enumerate(positions):
            p[9 + k] = v
        return self.comp(ident, name, 1, ctype, 0, phases, feeder,
            _rec("$CMPCHN", {4: spacing, 5: cond, 6: neutral, **p, 13: f"{kft:.6f}"}, 30))

    def load(self, ident, name, feeder, phases=7, delta=False, pq=((100, 50), (100, 50), (100, 50))):
        v = {17: "1.000000" if delta else "0.000000"}
        for k, (p, q) in enumerate(pq):
            v[21 + 2*k], v[22 + 2*k] = p, q
        return self.comp(ident, name, 0, 115, 0, phases, feeder, _rec("$CMPCHN", v, 40))

    def build(self, database):
        return build(self.components(), database)

    def components(self):
        handle, path = tempfile.mkstemp(suffix=".dew")
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            fh.write("\n".join(self.lines) + "\n")
        try:
            return read_components(path)
        finally:
            os.remove(path)

#
# Model file
#
def test_read_components():
    comps = read_components(IEEE13)
    assert len(comps) == 42
    reg = comps[2]
    assert reg["fields"][:8] == ["$CMP", "3", "0", "0", "0", "22", "123", "7"]
    assert reg["$CMPNAM"] == [["$CMPNAM", "REG1", ""]]
    assert reg["$CMPSERIALNUM"][0][1] == "VR-650-RG60"
    assert [x[1] for x in reg["$CMPADDPT"]] == ["49", "48"]
    assert reg["line"] == 9

def test_read_components_records(tmp_path):
    path = tmp_path / "a.dew"
    path.write_text("\n".join(["header line", _cmp(1, 1032, 1, 16, 7, -1), '$CMPNAM, "A, B",',
        "$CMP_NEWDATA1,", '$CMPNAM, "ignored",', _cmp(2, 513, 0, 0, 7, 1), '$CMPNAM, "N2",']) + "\n")
    comps = read_components(str(path))
    assert [c["$CMPNAM"][0][1] for c in comps] == ["A, B", "N2"]
    assert comps[1]["line"] == 6

def test_read_components_errors(tmp_path):
    with pytest.raises(DewError, match="unable to read"):
        read_components(str(tmp_path / "missing.dew"))
    (tmp_path / "a.dew").write_text("nothing\n")
    with pytest.raises(DewError, match="no \\$CMP record"):
        read_components(str(tmp_path / "a.dew"))
    (tmp_path / "b.dew").write_text("$CMP, 1, 2, 3,\n")
    with pytest.raises(DewError, match="b.dew:1: \\$CMP record has 5 fields"):
        read_components(str(tmp_path / "b.dew"))

#
# Database
#
def test_read_database(database):
    assert sorted(database) == sorted(["PTSUB", "PTXFRM", "APIXFRMCONIDX", "PTINST", "PTCAP", "APILEVIDX",
        "PTSWT", "PTLINESPC", "PTLINECOND", "PTCABCOND", "PTINSULIDX"])
    assert len(database["PTXFRM"]) == 536 and database["PTXFRM"][327]["STNAM"] == "IEEE 3Ph 500kVA 4.16/0.48 Yg:Yg"
    assert database["PTSUB"][16]["DPHABKV"] == 4.16

def test_read_database_errors(tmp_path):
    (tmp_path / "a.xlsx").write_text("not a workbook")
    with pytest.raises(DewError, match="is not an Excel workbook"):
        read_database(str(tmp_path / "a.xlsx"))
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    book.active.title = "OTHER"
    book.save(tmp_path / "b.xlsx")
    with pytest.raises(DewError, match="is not a DEW equipment database"):
        read_database(str(tmp_path / "b.xlsx"))
    book = openpyxl.Workbook()
    book.active.title = "PTSUB"
    book.active.append(["STNAM", "IPTROW", "DPHABKV"])
    book.active.append(["4.16", 0, 4.16])
    book.save(tmp_path / "c.xlsx")
    tables = read_database(str(tmp_path / "c.xlsx"))
    assert tables["PTSUB"] == [{"STNAM": "4.16", "IPTROW": 0, "DPHABKV": 4.16}] and tables["PTXFRM"] == []

#
# The IEEE 13-node feeder
#
def test_ieee13_objects(ieee13):
    objects, notes = ieee13
    assert notes == ["regulators keep the tap positions of the model (Control MANUAL)",
        "loads are constant power", "coordinates are not converted"]
    assert Counter(x["class"][10:] for x in objects) == {"node": 15, "load": 10, "overhead_line": 9,
        "line_configuration": 7, "line_spacing": 6, "overhead_line_conductor": 3, "underground_line": 2,
        "capacitor": 2, "regulator_configuration": 1, "regulator": 1, "transformer_configuration": 1,
        "transformer": 1, "switch": 1, "underground_line_conductor": 1}
    names = [x["name"] for x in objects]
    assert names.index("node_650") < names.index("line_spacing_50_BACN") < names.index("overhead_line_650632") < names.index("load_634")
    by = _by_name(objects)
    assert by["node_650"]["bustype"] == "SWING" and by["node_650"]["nominal_voltage"] == "2401.77712 V"
    assert by["node_634"]["nominal_voltage"] == "277.1200138 V"
    assert {x["phases"] for n, x in by.items() if n in ("node_645", "node_646")} == {"BCN"}
    assert by["node_611"]["phases"] == "CN" and by["node_652"]["phases"] == "AN"

def test_ieee13_lines(ieee13):
    by = _by_name(ieee13[0])
    # configuration 601: B, A, C on the positions of spacing 500
    assert by["line_spacing_50_BACN"] == {"class": "powerflow.line_spacing", "name": "line_spacing_50_BACN",
        "distance_AB": "2.5 ft", "distance_BC": "7 ft", "distance_AC": "4.5 ft", "distance_AN": "4.272001873 ft",
        "distance_BN": "5.656854249 ft", "distance_CN": "5 ft", "distance_BE": "28 ft", "distance_AE": "28 ft",
        "distance_CE": "28 ft", "distance_NE": "24 ft"}
    assert by["overhead_line_conductor_64"] == {"class": "powerflow.overhead_line_conductor", "name": "overhead_line_conductor_64",
        "geometric_mean_radius": "0.0313 ft", "resistance": "0.1858999824 Ohm/mile", "diameter": "0.927 in",
        "rating.summer.continuous": "730 A"}
    line = by["overhead_line_650632"]
    assert (line["from"], line["to"], line["phases"], line["length"]) == ("node_RG60", "node_632", "ABCN", "2000 ft")
    assert by[line["configuration"]]["conductor_N"] == "overhead_line_conductor_130"
    assert by["line_spacing_51_ACN"]["distance_AN"] == "5.656854249 ft"   # 604: A on position 1
    assert by["line_spacing_52_CN"] == {"class": "powerflow.line_spacing", "name": "line_spacing_52_CN",
        "distance_CN": "5.024937811 ft", "distance_CE": "29 ft", "distance_NE": "24 ft"}
    # 606: concentric neutral cables, no phase N
    ug = by["underground_line_692675"]
    assert ug["phases"] == "ABC" and by[ug["configuration"]]["spacing"] == "line_spacing_54_ABC"
    assert by["underground_line_conductor_14"] == {"class": "powerflow.underground_line_conductor",
        "name": "underground_line_conductor_14", "outer_diameter": "1.29 in", "conductor_gmr": "0.0171 ft",
        "conductor_diameter": "0.567 in", "conductor_resistance": "0.4099999728 Ohm/mile", "neutral_gmr": "0.00208 ft",
        "neutral_diameter": "0.064 in", "neutral_resistance": "14.87199996 Ohm/mile", "neutral_strands": "13",
        "insulation_relative_permitivitty": "2.43 unit", "rating.summer.continuous": "319 A"}
    # 607: a spacing that gives sequence impedances (IEEE: 1.3425+j0.5124 ohm/mile, 88.99 uS/mile)
    ts = by["underground_line_684652"]
    assert ts["phases"] == "AN" and ts["length"] == "800 ft"
    assert by[ts["configuration"]] == {"class": "powerflow.line_configuration", "name": "line_configuration_SEQ_56_A",
        "z11": "+1.34249808+0.5123976j Ohm/mile", "c11": "236.0564764 nF/mile"}

def test_ieee13_devices(ieee13):
    by = _by_name(ieee13[0])
    reg = by["regulator_configuration_REG1"]
    assert {k: reg[k] for k in ("connect_type", "band_center", "band_width", "raise_taps", "regulation",
        "power_transducer_ratio", "current_transducer_ratio", "Control", "Type", "tap_pos_A", "tap_pos_B", "tap_pos_C",
        "compensator_r_setting_A", "compensator_x_setting_C")} == {"connect_type": "WYE_WYE", "band_center": "2440 V",
        "band_width": "40 V", "raise_taps": "16", "regulation": "0.1", "power_transducer_ratio": "20",
        "current_transducer_ratio": "700", "Control": "MANUAL", "Type": "A", "tap_pos_A": "10", "tap_pos_B": "8",
        "tap_pos_C": "11", "compensator_r_setting_A": "3 V", "compensator_x_setting_C": "9 V"}
    assert (by["regulator_REG1"]["from"], by["regulator_REG1"]["to"]) == ("node_650", "node_RG60")
    xfm = by["transformer_configuration_327_WYE_WYE"]
    assert (xfm["power_rating"], xfm["primary_voltage"], xfm["secondary_voltage"], xfm["resistance"], xfm["reactance"]) == \
        ("500 kVA", "4159.999792 V", "479.9859198 V", "0.01100000005 pu.Ohm", "0.01999999492 pu.Ohm")
    assert by["switch_671692"]["status"] == "CLOSED" and by["switch_671692"]["phases"] == "ABCN"
    assert by["capacitor_CAP675"]["capacitor_B"] == "200000 VAr" and by["capacitor_CAP675"]["cap_nominal_voltage"] == "2401.77712 V"
    assert by["capacitor_CAP611"]["phases"] == "CN" and by["capacitor_CAP611"]["capacitor_C"] == "100000 VAr"

def test_ieee13_loads(ieee13):
    by = _by_name(ieee13[0])
    assert by["load_671"]["phases"] == "ABC" and by["load_671"]["constant_power_CA"] == "+385000+220000j VA"
    assert by["load_646"]["phases"] == "BC" and set(by["load_646"]) >= {"constant_power_BC"}
    assert by["load_692"]["phases"] == "AC" and by["load_692"]["constant_power_CA"] == "+170000+151000j VA"
    assert by["load_675"]["constant_power_B"] == "+68000+60000j VA" and by["load_675"]["parent"] == "node_675"
    total = sum(complex(v.split()[0]) for x in by.values() if x["class"] == "powerflow.load"
        for k, v in x.items() if k.startswith("constant_power"))
    assert abs(total - (3466e3 + 2102e3j)) < 1   # the IEEE total load

#
# Topology and conversion of the other component kinds
#
def test_topology(database):
    m = _Model()
    m.node(2, "N2", 1).node(3, "N3", 2)                       # a node fed by a node
    m.line(4, "L4", 3).comp(5, "SW5", 1, 4, 25, 7, 4, _rec("$CMPOPER", {5: 1}))  # line, then an open switch
    m.node(6, "N6", 5).node(7, "N7", 5)                       # two nodes fed by one switch
    m.comp(8, "F8", 1, 8, 2, 4, 6, _rec("$CMPOPER", {5: 1}))  # a blown fuse feeding no node
    m.comp(9, "X9", 99, 12, 0, 7, 6)                          # not converted, feeds nothing
    m.load(10, "L10", 7, phases=4, pq=((0, 0), (0, 0), (10, 5)))
    objects, notes = m.build(database)
    by = _by_name(objects)
    assert sorted(x for x in by if x.startswith("node_")) == ["node_F8", "node_L4", "node_N2", "node_N6"]
    assert by["node_N2"]["bustype"] == "SWING"
    assert (by["overhead_line_L4"]["from"], by["overhead_line_L4"]["to"]) == ("node_N2", "node_L4")
    assert (by["switch_SW5"]["from"], by["switch_SW5"]["to"], by["switch_SW5"]["status"]) == ("node_L4", "node_N6", "OPEN")
    assert by["switch_SW5"]["phase_B_state"] == "OPEN"
    fuse = by["fuse_F8"]
    assert (fuse["from"], fuse["to"], fuse["phases"], fuse["phase_C_status"], fuse["current_limit"]) == ("node_N6", "node_F8", "CN", "BLOWN", "100 A")
    assert by["load_L10"]["parent"] == "node_N6"
    assert notes == ["2 node(s) fed by a node, or by a component that feeds another node, are one node with it",
        "loads are constant power", "DEW components not converted: 1 class 99 type 12"]

def test_transformers(database):
    m = _Model()
    m.node(2, "N2", 1)
    m.comp(3, "T1", 16, 61, 395, 1, 2).node(4, "N4", 3)               # single phase 2.4/0.24 kV
    m.comp(5, "T2", 16, 59, 330, 7, 2).node(6, "N6", 5)               # D:D 4.16/0.48 kV
    m.comp(7, "T3", 16, 18, 336, 7, 2).node(8, "N8", 7)               # zero impedance
    m.comp(9, "T4", 16, 59, 313, 7, 2).node(10, "N10", 9)             # Yg:D, as WYE_WYE
    m.comp(11, "T5", 16, 61, 429, 2, 2).node(12, "N12", 11)           # single phase, 3-wire secondary
    objects, notes = m.build(database)
    by = _by_name(objects)
    one = by["transformer_configuration_395_SINGLE_PHASE"]
    assert (one["primary_voltage"], one["secondary_voltage"], one["powerA_rating"]) == ("2401.777 V", "240 V", "100 kVA")
    assert by["transformer_T1"]["phases"] == "AN" and by["node_N4"]["nominal_voltage"] == "240.000012 V"
    dd = by["transformer_configuration_330_DELTA_DELTA"]
    assert (dd["primary_voltage"], dd["secondary_voltage"]) == ("4160 V", "480 V") and by["transformer_T2"]["phases"] == "ABC"
    assert by["node_N6"]["nominal_voltage"] == "277.1281292 V"
    assert (by["transformer_configuration_336_WYE_WYE"]["resistance"], by["transformer_configuration_336_WYE_WYE"]["reactance"]) == ("0.0001 pu.Ohm", "0.001 pu.Ohm")
    assert by["transformer_configuration_313_WYE_WYE"]["secondary_voltage"] == "4160 V"
    assert notes[:3] == ["transformers with zero impedance get 0.0001+0.001j pu",
        "transformer connections other than Y:Y, D:D, and D:Y are converted as WYE_WYE (T4: Y:D)",
        "single phase transformers with 3-wire secondaries are converted as SINGLE_PHASE"]

def test_tape_shielded_cable(database):
    m = _Model()
    m.node(2, "N2", 1).line(3, "U3", 2, phases=1, ctype=46, spacing=55, positions=(0,), cond=25, neutral=16).node(4, "N4", 3)
    objects, notes = m.build(database)
    by = _by_name(objects)
    assert by["switch_U3"]["status"] == "CLOSED" and "underground_line_U3" not in by
    assert "underground lines of cables without concentric neutrals (TCONCENTNEU not 1) given by their conductors are replaced by closed switches" in notes

def test_build_errors(database):
    m = _Model()
    m.node(2, "N2", 1).node(2, "N3", 1)
    with pytest.raises(DewError, match="component id 2 is also on line"):
        m.build(database)
    m = _Model()
    m.lines = []
    m.node(2, "N2", -1)
    with pytest.raises(DewError, match="no substation"):
        m.build(database)
    m = _Model()
    m.node(2, "N2", 1).comp(3, "T", 16, 59, 9999, 7, 2).node(4, "N4", 3)
    with pytest.raises(DewError, match="component 3 \\(line 7\\) refers to row 9999 of PTXFRM"):
        m.build(database)
    m = _Model()
    m.node(2, "N2", 1).line(3, "L3", 2).node(4, "N4", -1).line(5, "L5", 4).node(6, "N6", 5)
    with pytest.raises(DewError, match="2 node\\(s\\) are not connected to a substation: node_N4, node_N6"):
        m.build(database)
    m = _Model()
    m.node(2, "N2", 1).comp(3, "X", 99, 12, 0, 7, 2).node(4, "N4", 3)
    with pytest.raises(DewError, match="component X .* is not converted and feeds other components"):
        m.build(database)
    m = _Model()
    m.node(2, "N2", 1).line(3, "L3", 2, phases=0).node(4, "N4", 3)
    with pytest.raises(DewError, match="has phase code 0"):
        m.build(database)
    m = _Model()
    m.node(2, "N2", 1).load(3, "D", 2, phases=1, delta=True, pq=((10, 5), (0, 0), (0, 0)))
    with pytest.raises(DewError, match="load D .* has power on AB, which its phases A do not have"):
        m.build(database)
    m = _Model()
    m.node(2, "N2", 1).line(3, "L3", 2, kft=0).node(4, "N4", 3)
    with pytest.raises(DewError, match="has length 0.000000 kft"):
        m.build(database)

#
# read(), with module powerflow
#
def test_database_of(tmp_path):
    shutil.copy(IEEE13, tmp_path / "feeder.dew")
    with pytest.raises(ModelError, match="no DEW equipment database for"):
        dew.database_of(str(tmp_path / "feeder.dew"))
    shutil.copy(DATABASE, tmp_path / "DataBase.xlsx")
    assert dew.database_of(str(tmp_path / "feeder.dew")) == str(tmp_path / "DataBase.xlsx")
    shutil.copy(DATABASE, tmp_path / "feeder.xlsx")
    assert dew.database_of(str(tmp_path / "feeder.dew")) == str(tmp_path / "feeder.xlsx")

def test_read(powerflow, tmp_path):
    model = Model()
    assert ca.format_of(IEEE13) == "dew"
    assert ca.read(model, IEEE13)[0] == "regulators keep the tap positions of the model (Control MANUAL)"
    assert "powerflow" in model.modules and len(model.objects) == 60
    assert model.globals.getvalue("powerflow::line_capacitance") in (True, "TRUE")
    with pytest.raises(ModelError, match="already exists"):
        dew.read(model, IEEE13, DATABASE)
    assert len(model.objects) == 60
    (tmp_path / "bad.dew").write_text("no records\n")
    with pytest.raises(ModelError, match="invalid DEW model: .* has no \\$CMP record"):
        dew.read(Model(), str(tmp_path / "bad.dew"), DATABASE)

def _voltage(model, node, phase):
    text = str(model.get_property(f"node_{node}", f"voltage_{phase}")).split()[0]
    magnitude, angle = re.fullmatch(r"([-+]?[\d.e+-]+?)([-+][\d.e+-]+)d", text).groups()
    nominal = float(str(model.get_property(f"node_{node}", "nominal_voltage")).split()[0])
    return float(magnitude) / nominal, float(angle)

def test_ieee13_power_flow(powerflow):
    # the published voltages, within 0.001 pu and 0.04 degrees although the
    # constant current and impedance loads of the feeder are constant power
    model = Model()
    model.read_glm('clock { starttime "2020-01-01 00:00:00 UTC"; stoptime "2020-01-01 00:00:00 UTC"; }')
    dew.read(model, IEEE13)
    runner = Runner(model=model)
    assert runner.returncode == 0, runner.stderr
    for node, phases in IEEE13_VOLTAGES.items():
        for phase, (magnitude, angle) in phases.items():
            got = _voltage(model, node, phase)
            assert abs(got[0] - magnitude) < 1e-3, (node, phase, got)
            assert abs(got[1] - angle) < 0.04, (node, phase, got)
