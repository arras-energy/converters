"""Tests of `converters.arras.cyme` and `_cyme` (`read()` tests need `module powerflow`)

The CYME databases are the IEEE 13- and 123-node test feeders of the
gridlabd converter tests, `autotest/IEEE-13-cyme.mdb` and
`autotest/IEEE-123-cyme.mdb` at the repository root.
"""
# pylint: disable=missing-function-docstring,redefined-outer-name,unused-argument,line-too-long,consider-using-from-import

import os
import re
from collections import Counter

import pytest

from arras.model import Model, ModelError
from arras.runner import Runner

import converters.arras as ca
import converters.arras.cyme as cyme
from converters.arras._cyme import read_tables, build, CymeError, POSITIONS

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
IEEE13 = os.path.join(ROOT, "autotest", "IEEE-13-cyme.mdb")
IEEE123 = os.path.join(ROOT, "autotest", "IEEE-123-cyme.mdb")

# IEEE 13-node feeder: published node voltages (pu, degrees), IEEE PES
# Distribution System Analysis Subcommittee, "Radial distribution test
# feeders" (https://cmte.ieee.org/pes-testfeeders/resources/)
IEEE13_VOLTAGES = {
    "RG60": {"A": (1.0625, 0.00), "B": (1.0500, -120.00), "C": (1.0687, 120.00)},
    "632": {"A": (1.0210, -2.49), "B": (1.0420, -121.72), "C": (1.0174, 117.83)},
    "633": {"A": (1.0180, -2.56), "B": (1.0401, -121.77), "C": (1.0148, 117.82)},
    "634": {"A": (0.9940, -3.23), "B": (1.0218, -122.22), "C": (0.9960, 117.34)},
    "645": {"B": (1.0329, -121.90), "C": (1.0155, 117.86)},
    "646": {"B": (1.0311, -121.98), "C": (1.0134, 117.90)},
    "671": {"A": (0.9900, -5.30), "B": (1.0529, -122.34), "C": (0.9778, 116.02)},
    "680": {"A": (0.9900, -5.30), "B": (1.0529, -122.34), "C": (0.9778, 116.02)},
    "684": {"A": (0.9881, -5.32), "C": (0.9758, 115.92)},
    "611": {"C": (0.9738, 115.78)},
    "652": {"A": (0.9825, -5.25)},
    "692": {"A": (0.9900, -5.31), "B": (1.0529, -122.34), "C": (0.9777, 116.02)},
    "675": {"A": (0.9835, -5.56), "B": (1.0553, -122.52), "C": (0.9758, 116.03)},
}

@pytest.fixture(scope="module")
def tables13():
    return read_tables(IEEE13)

@pytest.fixture(scope="module")
def tables123():
    return read_tables(IEEE123)

def _objects(tables, voltage=None):
    objects, notes = build(tables, voltage)
    return {x["name"]: x for x in objects}, notes

def _classes(objects):
    return dict(Counter(x["class"].split(".")[1] for x in objects.values()))

def test_positions():
    # every permutation of one, two, and three phases, in that order
    assert len(POSITIONS) == len(set(POSITIONS)) == 15
    assert [len(x) for x in POSITIONS] == [1]*3 + [2]*6 + [3]*6
    assert POSITIONS[11] == "BAC" and POSITIONS[13] == "CAB" and POSITIONS[8] == "CB" and POSITIONS[4] == "AC"

def test_ieee13_objects(tables13):
    objects, notes = _objects(tables13)
    assert notes == [
        "regulators keep the tap positions of the database (Control MANUAL)",
        "source impedances not converted: the swing nodes hold the source voltage",
    ]
    assert _classes(objects) == {"node": 16, "regulator_configuration": 1, "line_spacing": 5,
        "overhead_line_conductor": 3, "line_configuration": 7, "transformer_configuration": 1,
        "switch": 2, "regulator": 1, "overhead_line": 11, "transformer": 1, "capacitor": 2, "load": 10}
    # load and capacitor sections join their nodes to the bus
    assert "node_LOAD611" not in objects and "node_L611CAP" not in objects
    assert objects["node_650"]["bustype"] == "SWING" and "voltage_A" not in objects["node_650"]
    assert objects["node_684"]["phases"] == "ACN" and objects["node_611"]["phases"] == "CN"
    assert objects["node_634"]["nominal_voltage"] == "277.1281292 V"
    assert objects["node_632"]["nominal_voltage"] == "2401.77712 V"

def test_ieee13_lines(tables13):
    objects, _ = _objects(tables13)
    # configuration 601: phasing B A C on spacing 500 (ConductorPosition 11)
    line = objects["overhead_line_L650_632"]
    assert (line["from"], line["to"], line["phases"], line["length"]) == ("node_RG60", "node_632", "ABCN", "2000.000656 ft")
    config = objects[line["configuration"]]
    assert config["spacing"] == "line_spacing_500_BACN"
    assert [config[f"conductor_{x}"] for x in "ABCN"] == ["overhead_line_conductor_556_500"]*3 + ["overhead_line_conductor_4/0"]
    spacing = objects["line_spacing_500_BACN"]
    assert {k: spacing[k] for k in ("distance_AB", "distance_AC", "distance_BC", "distance_CN", "distance_NE")} == \
        {"distance_AB": "2.5 ft", "distance_AC": "4.5 ft", "distance_BC": "7 ft", "distance_CN": "5 ft", "distance_NE": "24 ft"}
    conductor = objects["overhead_line_conductor_556_500"]
    assert (conductor["geometric_mean_radius"], conductor["resistance"], conductor["diameter"]) == \
        ("0.0311 ft", "0.1859999328 Ohm/mile", "0.927 in")
    # configuration 603: phasing C B (ConductorPosition 8) on spacing 505
    assert objects[objects["overhead_line_L632_645"]["configuration"]]["spacing"] == "line_spacing_505_CBN"
    assert objects["overhead_line_L632_645"]["phases"] == "BCN"
    # unbalanced line 606 (Kersting's Z606 in ohm/km, mutual terms averaged by CYME)
    config = objects[objects["overhead_line_L692_675"]["configuration"]]
    assert config["z11"] == "+0.7981992184+0.4463000594j Ohm/mile"
    assert config["z12"] == config["z21"] == "+0.3077999148+0.01709928j Ohm/mile"
    assert config["c11"] == "257.0078372 nF/mile"
    assert objects["overhead_line_L684_652"]["phases"] == "AN"

def test_ieee13_devices(tables13):
    objects, _ = _objects(tables13)
    regulator = objects["regulator_650REG"]
    assert (regulator["from"], regulator["to"]) == ("node_7", "node_RG60")
    config = objects[regulator["configuration"]]
    assert {k: config[k] for k in ("tap_pos_A", "tap_pos_B", "tap_pos_C", "regulation", "raise_taps", "Control", "Type",
        "band_width", "current_transducer_ratio", "power_transducer_ratio")} == {"tap_pos_A": "10", "tap_pos_B": "8",
        "tap_pos_C": "11", "regulation": "0.1", "raise_taps": "16", "Control": "MANUAL", "Type": "A",
        "band_width": "40 V", "current_transducer_ratio": "700", "power_transducer_ratio": "20"}
    config = objects[objects["transformer_L633_634_XFM_1"]["configuration"]]
    assert {k: config[k] for k in ("connect_type", "power_rating", "primary_voltage", "secondary_voltage", "resistance", "reactance")} == {
        "connect_type": "WYE_WYE", "power_rating": "500.00102 kVA", "primary_voltage": "4160 V",
        "secondary_voltage": "480 V", "resistance": "0.01100017551 pu.Ohm", "reactance": "0.01999941909 pu.Ohm"}
    assert objects["switch_L671_692_SW-1"]["status"] == "CLOSED"
    capacitor = objects["capacitor_L675CAP"]
    assert (capacitor["parent"], capacitor["phases"], capacitor["capacitor_A"], capacitor["cap_nominal_voltage"]) == \
        ("node_675", "ABCN", "200000 VAr", "2401.78 V")

def test_ieee13_loads(tables13):
    objects, _ = _objects(tables13)
    # wye constant power, current, and impedance
    assert objects["load_LOAD634"]["constant_power_A"] == "+160000+110000j VA"
    assert objects["load_LOAD611"]["constant_current_C"] == "-6.544307366+77.95241161j A"
    assert objects["load_LOAD652"]["constant_impedance_A"] == "+31.05013737+20.86181105j Ohm"
    # delta constant power, current, and impedance
    load = objects["load_LOAD671"]
    assert (load["phases"], load["constant_power_AB"], load["constant_power_CA"]) == ("ABC", "+385000+220000j VA", "+385000+220000j VA")
    assert objects["load_LOAD692"]["constant_current_CA"] == "-17.24142275+51.86774903j A"
    assert objects["load_LOAD646"]["constant_impedance_BC"] == "+56.59928333+32.48306695j Ohm"
    # the distributed load: 2/3 a quarter along the line, 1/3 at its end
    assert objects["overhead_line_L632_671"]["to"] == objects["overhead_line_L632_671_2"]["from"] == "node_L632_671_1"
    assert objects["overhead_line_L632_671"]["length"] == "500.000164 ft"
    assert objects["load_L632_671-1"]["parent"] == "node_L632_671_1"
    assert objects["load_L632_671-1"]["constant_power_C"] == "+78000+45333.33333j VA"
    assert objects["load_L632_671-1_to"]["parent"] == "node_671"
    assert objects["load_L632_671-1_to"]["constant_power_C"] == "+39000+22666.66667j VA"
    total = sum(complex(v.split()[0]) for x in objects.values() if x["class"] == "powerflow.load"
        for k, v in x.items() if k.startswith("constant_power_"))
    assert abs(total - complex(2768e3, 1653e3)) < 1    # the constant power loads of the IEEE data

def test_ieee123_objects(tables123):
    objects, notes = _objects(tables123)
    assert notes == [
        "lines of zero length are not added: their ends are one node",
        "regulators keep the tap positions of the database (Control MANUAL)",
        "transformers with zero impedance get 0.0001+0.001j pu",
        "the database has no source: nominal voltage 2.4 kV line to neutral from the rating of regulator RG1",
        "1 switching device(s) have only the phases of the links at both their nodes",
    ]
    assert _classes(objects) == {"node": 135, "line_spacing": 11, "overhead_line_conductor": 3, "line_configuration": 12,
        "regulator_configuration": 4, "transformer_configuration": 1, "overhead_line": 117, "switch": 13,
        "recloser": 1, "regulator": 4, "transformer": 1, "capacitor": 4, "load": 85}
    # the switch, line, and regulator of one section, in the order of their location
    assert (objects["switch_150-149"]["from"], objects["switch_150-149"]["to"]) == ("node_28663", "node_150-149_1")
    assert (objects["regulator_RG1"]["from"], objects["regulator_RG1"]["to"]) == ("node_150-149_1", "node_149")
    assert [objects["regulator_configuration_RG4"][f"tap_pos_{x}"] for x in "ABC"] == ["8", "1", "5"]
    assert objects["regulator_configuration_RG1"]["control_level"] == "BANK"
    assert objects["regulator_RG2"]["phases"] == "AN" and objects["regulator_RG3"]["phases"] == "ACN"
    # normally open switches
    assert sorted(x for x, o in objects.items() if o.get("status") == "OPEN") == \
        ["switch_151-300", "switch_250-251", "switch_300-350", "switch_450-451", "switch_54-94", "switch_95-195"]
    assert objects["switch_54-94"]["phases"] == "AN"
    config = objects[objects["transformer_XF1"]["configuration"]]
    assert config["connect_type"] == "DELTA_DELTA" and objects["transformer_XF1"]["phases"] == "ABC"
    assert objects["node_150"]["nominal_voltage"] == "2400 V"
    assert objects["node_610"]["nominal_voltage"] == "276.9230769 V"     # 0.48/4.16 of it
    # three customer load rows of load 47 (constant current, 35+25j kVA a phase)
    assert [objects["load_F47"][f"constant_current_{x}"] for x in "ABC"] == \
        ["+14.58333333-10.41666667j A", "-16.31276462-7.421203805j A", "+1.729431289+17.83787047j A"]

def test_ieee123_voltage(tables123):
    objects, notes = _objects(tables123, 4.16)
    assert not any("has no source" in x for x in notes)
    assert objects["node_150"]["nominal_voltage"] == "2401.77712 V"
    assert objects["node_610"]["nominal_voltage"] == "277.1281292 V"
    assert "voltage_A" not in objects["node_150"]

def test_errors(tmp_path):
    path = tmp_path / "bad.mdb"
    path.write_text("not a database")
    with pytest.raises(CymeError, match="is not a Microsoft Access database"):
        read_tables(str(path))
    with pytest.raises(ModelError, match="invalid CYME database: .* is not a Microsoft Access database"):
        cyme.read(Model(), str(path))
    with pytest.raises(CymeError, match="the database has no sections"):
        build({name: [] for name in ("CYMSECTION",)} | {"CYMSECTIONDEVICE": []})
    assert ca.format_of("feeder.MDB") == "mdb"
    with pytest.raises(ModelError, match="format 'mdb' cannot be written"):
        ca.write(Model(), str(tmp_path / "a.mdb"))

#
# read() and the power flow, with module powerflow
#
def _voltage(model, node, phase):
    text = str(model.get_property(f"node_{node}", f"voltage_{phase}")).split()[0]
    magnitude, angle = re.fullmatch(r"([-+]?[\d.e+-]+?)([-+][\d.e+-]+)d", text).groups()
    nominal = float(str(model.get_property(f"node_{node}", "nominal_voltage")).split()[0])
    return float(magnitude) / nominal, float(angle)

def _solve(path, voltage=None):
    model = Model()
    model.read_glm('clock { starttime "2020-01-01 00:00:00 UTC"; stoptime "2020-01-01 00:00:00 UTC"; }')
    notes = cyme.read(model, path, voltage)
    runner = Runner(model=model)
    assert runner.returncode == 0, runner.stderr
    return model, notes

def test_read(powerflow):
    model = Model()
    assert ca.read(model, IEEE13)[0] == "regulators keep the tap positions of the database (Control MANUAL)"
    assert "powerflow" in model.modules and len(model.objects) == 60
    assert model.globals.getvalue("powerflow::line_capacitance") in (True, "TRUE")
    with pytest.raises(ModelError, match="already exists"):
        cyme.read(model, IEEE13)
    assert len(model.objects) == 60

def test_ieee13_power_flow(powerflow):
    # the converted feeder gives the published voltages within their rounding
    model, _ = _solve(IEEE13)
    for node, phases in IEEE13_VOLTAGES.items():
        for phase, (magnitude, angle) in phases.items():
            got = _voltage(model, node, phase)
            assert abs(got[0] - magnitude) < 3e-4, (node, phase, got)
            assert abs(got[1] - angle) < 0.06, (node, phase, got)

def test_ieee123_power_flow(powerflow):
    model, _ = _solve(IEEE123, 4.16)
    # regulator 1 (gang, taps 7) and regulator 4 (taps 8, 1, 5) at no voltage drop
    assert all(abs(_voltage(model, "149", x)[0] - (1 + 7*0.00625)) < 1e-4 for x in "ABC")
    volts = [_voltage(model, name[5:], x)[0] for name, obj in model.objects.items()
        if obj.oclass.name == "node" for x in "ABC" if x in obj["phases"]]
    volts = [v for v in volts if v > 0.5]   # nodes behind open switches are out of service
    assert 0.98 < min(volts) and max(volts) < 1.05
