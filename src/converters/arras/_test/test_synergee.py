"""Tests of `converters.arras.synergee` and `_synergee` (`read()` tests need `module powerflow`)

The SynerGEE databases are the sample feeder of NREL DiTTo's Synergi tests
(`data/synergee/m4.mdb` and its warehouse `data/synergee/Warehouse.mdb`,
see `data/README.md`); the other tests build small feeders as tables.
"""
# pylint: disable=missing-function-docstring,redefined-outer-name,unused-argument,line-too-long,consider-using-from-import,too-many-arguments,too-many-positional-arguments,wrong-import-order

import cmath
import math
import os
import re
import shutil
from collections import Counter

import pytest

from arras.model import Model, ModelError
from arras.runner import Runner

import converters.arras as ca
import converters.arras.synergee as synergee
from converters.arras._synergee import read_tables, build, find_warehouse, SynergeeError

from conftest import data

M4 = data(os.path.join("synergee", "m4.mdb"))
WAREHOUSE = data(os.path.join("synergee", "Warehouse.mdb"))

@pytest.fixture(scope="module")
def tables():
    return read_tables(M4)

def _objects(tables, voltage=None):
    objects, notes = build(tables, voltage)
    return {x["name"]: x for x in objects}, notes

def _classes(objects):
    return dict(Counter(x["class"].split(".")[1] for x in objects.values()))

#
# A small feeder, as tables
#
def _section(sid, a, b, phases="ABCN", conductor="C1", length=1000.0, **values):
    return {"SectionId": sid, "FeederId": "F1", "FromNodeId": a, "ToNodeId": b, "SectionPhases": phases,
        "PhaseConductorId": conductor, "NeutralConductorId": conductor, "ConfigurationId": "CFG",
        "SectionLength_MUL": length, "AveHeightAboveGround_MUL": 30.0, "IdenticalPhaseConductors": 1,
        "UseEquivSpacing": 0, "PositionCode": 0, "IsFromEndOpen": 0, "IsToEndOpen": 0,
        "PercentSpotLoadConstImpedance": 40.0, "PercentSpotLoadConstCurrent": 30.0,
        "PercentDistLoadConstImpedance": 0.0, "PercentDistLoadConstCurrent": 0.0,
        "LoadConnectionPhaseGnd": 1, "SpotLoadIsOff": 0, **values}

def _load(sid, spot=1, kw=(0, 0, 0), kvar=(0, 0, 0), where="C"):
    row = {"SectionId": sid, "IsSpotLoad": spot, "LocationToModelSpotLoads": where}
    for k in range(3):
        row[f"Phase{k+1}Kw"], row[f"Phase{k+1}Kvar"] = kw[k], kvar[k]
    return row

def _feeder(units="English2"):
    return {
        "SAI_Control": [{"LengthUnits": units, "VoltageFactor": 120.0, "Frequency": 60, "Phase1": "A", "Phase2": "B", "Phase3": "C"}],
        "InstFeeders": [{"FeederId": "F1", "NominalKvll": 12.47, "BusVoltageLevel": 123.0}],
        "Node": [{"NodeId": x} for x in ("F1", "N1", "N2", "N3", "N4", "N5", "N6", "N7", "N8", "N9")],
        "InstSection": [
            _section("S1", "F1", "N1"),
            _section("S2", "N1", "N2", conductor="CAB", length=500.0),
            _section("S3", "N3", "N2", phases="A  N", length=400.0),           # turned: N2 is nearer the source
            _section("S4", "N2", "N4", length=200.0),
            _section("S5", "N4", "N5", phases=" BCN", IsToEndOpen=1),
            _section("S6", "N4", "N6", length=0.0),
            _section("S7", "N6", "N7", conductor="XX", length=300.0),
            _section("S8", "N7", "N8", phases="AB N", LoadConnectionPhaseGnd=0),
            _section("S9", "N5", "N9"),
        ],
        "InstSwitches": [{"SectionId": "S1", "UniqueDeviceId": "SW1", "NearFromNode": 1, "SwitchIsOpen": 0}],
        "InstFuses": [{"SectionId": "S3", "UniqueDeviceId": "FU1", "NearFromNode": 0, "FuseIsOpen": 0, "ConnectedPhases": "A"}],
        "InstPrimaryTransformers": [{"SectionId": "S2", "UniqueDeviceId": "T1", "NearFromNode": 0, "HighSideNearFromNode": 1,
            "TransformerType": "12.47/4.16", "HighSideConnectionCode": "", "LowSideConnectionCode": "", "TapSetting": 1.0}],
        "InstRegulators": [{"SectionId": "S4", "UniqueDeviceId": "R1", "NearFromNode": 1, "ConnectedPhases": "ABC",
            "RegulatorType": "REG", "RegulatorConfiguration": "YG", "ManualTapOperation": 1, "TapsAreGangOperated": 0,
            "TapPositionPhase1": 2, "TapPositionPhase2": 3, "TapPositionPhase3": 4, "RegulatorIsOn": 1,
            "ForwardVoltageSettingPhase1": 122.0, "ForwardBWDialPhase1": 2.0, "TimeDelaySec": 30.0, "TapChangeSec": 5.0}],
        "InstCapacitors": [{"SectionId": "S4", "UniqueDeviceId": "CAP1", "FixedKvarPhase1": 100.0, "FixedKvarPhase2": 100.0,
            "FixedKvarPhase3": 100.0, "ConnectedPhases": "ABC", "ConnectionType": "YG"}],
        "InstLargeCust": [{"SectionId": "S4", "UniqueDeviceId": "LC1", "CustomerIsOn": 1, "LoadPct": 50.0,
            "LoadPctConstZ": 0.0, "LoadPctConstI": 0.0, "LoadPhase1Kw": 100.0, "LoadPhase1Kvar": 50.0,
            "GenPhase1Kw": 30.0, "GenPct": 100.0, "GenerationIsOn": 1, "LoadConnectionPhaseGnd": 1}],
        "Loads": [_load("S3", spot=0, kw=(30, 0, 0), kvar=(15, 0, 0)), _load("S4", kw=(10, 20, 30), kvar=(5, 10, 15)),
            _load("S8", kw=(60, 0, 0), kvar=(30, 0, 0), where="T"), _load("S9", kw=(1, 1, 1))],
        "InstDTrans": [{"SectionId": "S4", "DTranId": "D1"}],
        "SAI_Equ_Control": [{"LengthUnits": units}],
        "DevConductors": [
            {"ConductorName": "C1", "ConductorType": "Bare", "ActualImpedance": 0, "CableGMR_MUL": 0.0111,
                "CableResistance_PerLUL": 1.0666, "PosSequenceResistance_PerLUL": 1.057, "Diameter_SUL": 0.368, "ContinuousCurrentRating": 245},
            {"ConductorName": "CAB", "ConductorType": "Conc", "ActualImpedance": 1,
                "PosSequenceResistance_PerLUL": 0.6, "PosSequenceReactance_PerLUL": 0.3, "PosSequenceAdmittance_PerLUL": 100.0,
                "ZeroSequenceResistance_PerLUL": 1.5, "ZeroSequenceReactance_PerLUL": 0.9, "ZeroSequenceAdmittance_PerLUL": 0.0},
        ],
        "DevConfig": [{"ConfigName": "CFG", "Position1_X_MUL": 0.0, "Position1_Y_MUL": 4.0, "Position2_X_MUL": 2.5, "Position2_Y_MUL": 4.0,
            "Position3_X_MUL": 7.0, "Position3_Y_MUL": 4.0, "Neutral_X_MUL": 4.0, "Neutral_Y_MUL": 0.0}],
        "DevTransformers": [{"TransformerName": "12.47/4.16", "IsThreePhaseUnit": 1, "HighSideRatedKv": 12.47, "LowSideRatedKv": 4.16,
            "TransformerRatedKva": 1000.0, "PercentImpedance": 5.0, "PercentResistance": 1.0,
            "HighVoltageConnectionCode": "D", "LowVoltageConnectionCode": "YG"}],
        "DevRegulators": [{"RegulatorName": "REG", "NumberOfTaps": 32, "RaiseAndLowerMaxPercentage": 10.0, "PTRatio": 20.0,
            "CTRating": 700.0, "IsTypeA": 1, "PercentZOnRegulatorBase": 0.0}],
    }

def test_feeder_topology():
    objects, notes = _objects(_feeder())
    assert objects["node_F1"]["bustype"] == "SWING"
    assert objects["node_F1"]["voltage_A"] == "+7379.546803+0j V"       # 123/120 of 12.47 kV
    # S1: the switch at the from node, then the line
    assert (objects["switch_SW1"]["from"], objects["switch_SW1"]["to"]) == ("node_F1", "node_S1_1")
    assert (objects["overhead_line_S1"]["from"], objects["overhead_line_S1"]["to"]) == ("node_S1_1", "node_N1")
    # S3 is turned to start at N2, its fuse (at its to node) first
    assert (objects["fuse_FU1"]["from"], objects["fuse_FU1"]["to"]) == ("node_N2", "node_S3_2")
    assert objects["overhead_line_S3"]["phases"] == "AN" and objects["node_N3"]["phases"] == "AN"
    # S6 has zero length: N4 and N6 are one node
    assert "node_N6" not in objects and objects["switch_S7"]["from"] == "node_N4"
    # S5 is open at its to node: N5 and S9 beyond it are not supplied
    assert "node_N5" not in objects and "node_N9" not in objects and "load_S9" not in objects
    assert "switch_S5_to" not in objects and objects["overhead_line_S5"]["phases"] == "BCN"
    assert sorted(notes) == sorted([
        "distribution transformers (InstDTrans; the section loads are on the primary) not converted: 1",
        "node coordinates not converted",
        "regulators with ManualTapOperation keep their tap positions (Control MANUAL)",
        "shunt capacitors are rated at the nominal voltage of their node",
        "1 section(s) of zero length not added: their ends are one node",
        "9 node phase(s) are not supplied with the switch states of the database (open devices, or sections without the phase between them and a source): they are not added, with the open devices next to them, since the power flow cannot solve them",
        "large customer generation (InstLargeCust) not converted: 1 generator(s), 30 kW",
        "conductors not in the warehouse (DevConductors): XX; their 1 section(s), 300 ft, are closed switches",
    ])

def test_feeder_lines():
    objects, _ = _objects(_feeder())
    line = objects["overhead_line_S1"]
    assert line["length"] == "1000 ft"
    config = objects[line["configuration"]]
    assert {k: config[k] for k in ("conductor_A", "conductor_B", "conductor_C", "conductor_N")} == {x: "overhead_line_conductor_C1" for x in ("conductor_A", "conductor_B", "conductor_C", "conductor_N")}
    assert objects["overhead_line_conductor_C1"] == {"class": "powerflow.overhead_line_conductor", "name": "overhead_line_conductor_C1",
        "geometric_mean_radius": "0.0111 ft", "resistance": "1.0666 Ohm/mile", "diameter": "0.368 in", "rating.summer.continuous": "245 A"}
    spacing = objects[config["spacing"]]
    assert {k: spacing[k] for k in ("distance_AB", "distance_BC", "distance_AC", "distance_AN", "distance_AE", "distance_NE")} == \
        {"distance_AB": "2.5 ft", "distance_BC": "4.5 ft", "distance_AC": "7 ft", "distance_AN": "5.656854249 ft",
            "distance_AE": "34 ft", "distance_NE": "30 ft"}
    # a single-phase line takes the position of its phase
    spacing = objects[objects[objects["overhead_line_S3"]["configuration"]]["spacing"]]
    assert set(spacing) == {"class", "name", "distance_AN", "distance_AE", "distance_NE"}
    # the cable: self (2 Z1 + Z0)/3, mutual (Z0 - Z1)/3, susceptance uS -> nF
    cable = objects["underground_line_S2"]
    config = objects[cable["configuration"]]
    assert (config["z11"], config["z12"]) == ("+0.9+0.5j Ohm/mile", "+0.3+0.2j Ohm/mile")
    assert config["c11"] == f"{100 / (2 * math.pi * 60) * 1e3:.10g} nF/mile" and config["c12"] == "0 nF/mile"
    # the line of the missing conductor
    assert objects["switch_S7"]["status"] == "CLOSED" and objects["switch_S7"]["phases"] == "ABCN"

def test_feeder_devices():
    objects, _ = _objects(_feeder())
    transformer = objects["transformer_T1"]
    assert (transformer["from"], transformer["to"]) == ("node_S2_1", "node_N2")
    config = objects[transformer["configuration"]]
    assert {k: config[k] for k in ("connect_type", "power_rating", "primary_voltage", "secondary_voltage", "resistance", "reactance")} == {
        "connect_type": "DELTA_GWYE", "power_rating": "1000 kVA", "primary_voltage": "12470 V", "secondary_voltage": "4160 V",
        "resistance": "0.01 pu.Ohm", "reactance": "0.04898979486 pu.Ohm"}
    assert objects["node_N2"]["nominal_voltage"] == "2401.77712 V"
    regulator = objects["regulator_R1"]
    assert (regulator["from"], regulator["to"], regulator["phases"]) == ("node_N2", "node_S4_1", "ABCN")
    config = objects[regulator["configuration"]]
    assert {k: config[k] for k in ("Control", "Type", "tap_pos_A", "tap_pos_B", "tap_pos_C", "band_center", "band_width",
        "power_transducer_ratio", "current_transducer_ratio", "raise_taps", "regulation", "dwell_time", "time_delay")} == {
        "Control": "MANUAL", "Type": "A", "tap_pos_A": "2", "tap_pos_B": "3", "tap_pos_C": "4", "band_center": "2440 V",
        "band_width": "40 V", "power_transducer_ratio": "20", "current_transducer_ratio": "700", "raise_taps": "16",
        "regulation": "0.1", "dwell_time": "30 s", "time_delay": "5 s"}
    capacitor = objects["capacitor_CAP1"]
    assert (capacitor["parent"], capacitor["phases"], capacitor["capacitor_A"], capacitor["cap_nominal_voltage"]) == \
        ("node_N4", "ABCN", "100000 VAr", "2401.77712 V")

def test_feeder_regulator_control():
    tables = _feeder()
    tables["InstRegulators"][0]["ManualTapOperation"] = 0
    objects, _ = _objects(tables)
    assert objects["regulator_configuration_R1"]["Control"] == "OUTPUT_VOLTAGE"
    assert objects["regulator_configuration_R1"]["band_center"] == "2440 V"
    tables["InstRegulators"][0]["ForwardRDialPhase1"] = 3.0
    objects, _ = _objects(tables)
    config = objects["regulator_configuration_R1"]
    assert (config["Control"], config["band_center"], config["band_width"], config["compensator_r_setting_A"]) == \
        ("LINE_DROP_COMP", "122 V", "2 V", "3 V")
    tables["InstRegulators"][0]["IsBypassed"] = 1
    objects, notes = _objects(tables)
    assert objects["regulator_R1"]["class"] == "powerflow.switch" and "regulator_configuration_R1" not in objects
    assert "bypassed and switched off regulators are closed switches" in notes

def test_feeder_loads():
    objects, _ = _objects(_feeder())
    # spot load at the middle of S4, 40% impedance, 30% current, 30% power
    assert objects["overhead_line_S4"]["length"] == objects["overhead_line_S4_2"]["length"] == "100 ft"
    load = objects["load_S4"]
    assert load["parent"] == "node_S4_2" and load["phases"] == "ABCN"
    assert load["constant_power_B"] == "+6000+3000j VA"
    vnom = 4160 / math.sqrt(3)
    assert complex(load["constant_impedance_A"].split()[0]) == pytest.approx(vnom**2 / complex(4000, -2000))
    # the large customer, at half its load, all constant power
    assert objects["load_LC1"]["parent"] == "node_S4_2" and objects["load_LC1"]["constant_power_A"] == "+50000+25000j VA"
    # the distributed load of S3 (turned): 2/3 a quarter along from N2, 1/3 at N3
    assert objects["load_S3"]["parent"] == objects["overhead_line_S3_2"]["to"]
    assert objects["overhead_line_S3_2"]["length"] == "100 ft" and objects["overhead_line_S3"]["length"] == "300 ft"
    assert objects["load_S3"]["constant_power_A"] == "+20000+10000j VA"
    assert objects["load_S3_end"]["parent"] == "node_N3" and objects["load_S3_end"]["constant_power_A"] == "+10000+5000j VA"
    # a phase to phase load at the to node
    load = objects["load_S8"]
    assert (load["parent"], load["phases"]) == ("node_N8", "AB")
    assert complex(load["constant_current_AB"].split()[0]) == pytest.approx((complex(18000, 9000) / (4160 * complex(math.cos(math.radians(30)), math.sin(math.radians(30))))).conjugate())

def test_feeder_units():
    # metric databases: lengths in m, positions in m, impedances per km
    tables = _feeder("Metric")
    objects, _ = _objects(tables)
    assert objects["overhead_line_S1"]["length"] == f"{1000 / 0.3048:.10g} ft"
    assert objects["overhead_line_conductor_C1"]["resistance"] == f"{1.0666 * 1.609344:.10g} Ohm/mile"
    assert objects["overhead_line_conductor_C1"]["diameter"] == f"{0.368 / 25.4:.10g} in"
    tables["SAI_Control"][0]["LengthUnits"] = "Furlongs"
    with pytest.raises(SynergeeError, match="length units 'furlongs' are not known"):
        build(tables)

def test_feeder_errors():
    tables = _feeder()
    tables["InstPrimaryTransformers"][0]["TransformerType"] = "NONE"
    with pytest.raises(SynergeeError, match="transformer type 'NONE' of transformer 'T1' is not in DevTransformers"):
        build(tables)
    tables = _feeder()
    tables["InstFeeders"][0]["FeederId"] = "F2"
    with pytest.raises(SynergeeError, match="no feeder has a node named after it"):
        build(tables)
    with pytest.raises(SynergeeError, match="the database has no sections"):
        build({"InstSection": []})

#
# The sample database
#
def test_sample_objects(tables):
    objects, notes = _objects(tables)
    assert notes == [
        "DevTransformers has 2 row(s) whose name an earlier row has, with other values: the first is used",
        "distribution transformers (InstDTrans; the section loads are on the primary) not converted: 212",
        "node coordinates not converted",
        "overhead lines on bare conductors take the positions of their configuration (DevConfig); equivalent spacings (UseEquivSpacing) are not used",
        "regulator impedances (PercentZOnRegulatorBase) not converted",
        "transformers without resistance get 0.0001 pu",
        "216 node phase(s) are not supplied with the switch states of the database (open devices, or sections without the phase between them and a source): they are not added, with the open devices next to them, since the power flow cannot solve them",
        "source impedances not converted: the swing nodes hold the source voltage",
        "large customer generation (InstLargeCust) not converted: 83 generator(s), 4775.4 kW",
        "conductors not in the warehouse (DevConductors): #2 CU OH, #4 CU OH, #6 CU OH; their 35 section(s), 7846 ft, are closed switches",
    ]
    assert _classes(objects) == {"node": 1030, "overhead_line": 626, "underground_line": 293, "load": 170, "switch": 79,
        "fuse": 29, "line_configuration": 22, "line_spacing": 7, "overhead_line_conductor": 6, "regulator_configuration": 3,
        "regulator": 3, "transformer_configuration": 1, "transformer": 1}
    assert objects["node_MIKILUA_4"]["bustype"] == "SWING" and objects["node_MIKILUA_4"]["nominal_voltage"] == "7199.557857 V"
    # the 12.47/11.5 kV autotransformer, fed from its high side (at the section's to node)
    config = objects[objects["transformer_92257"]["configuration"]]
    assert (config["primary_voltage"], config["secondary_voltage"], config["connect_type"]) == ("12470 V", "11500 V", "WYE_WYE")
    assert objects["node_2000401_STEPTRANSFORMER"]["nominal_voltage"] == "6639.528096 V"
    # the single-phase regulators, automatic, 6.6 kV / PT 55
    config = objects["regulator_configuration_1000014_73863"]
    assert (config["Control"], config["band_center"], config["Type"], config["PT_phase"]) == ("OUTPUT_VOLTAGE", "6600 V", "B", "B")
    # the open switches and fuses that are left join supplied nodes
    assert all(objects[x["from"]]["phases"] and objects[x["to"]]["phases"] for x in objects.values() if x.get("status") == "OPEN")
    total = sum(complex(v.split()[0]) for x in objects.values() if x["class"] == "powerflow.load"
        for k, v in x.items() if k.startswith("constant_power_"))
    assert abs(total - complex(1528224, 947160)) < 1

def test_find_warehouse(tmp_path):
    assert find_warehouse(M4) == WAREHOUSE
    shutil.copy(M4, tmp_path / "model.mdb")
    assert find_warehouse(str(tmp_path / "model.mdb")) is None
    with pytest.raises(SynergeeError, match="has no equipment tables and no Warehouse.mdb is next to it"):
        read_tables(str(tmp_path / "model.mdb"))
    shutil.copy(WAREHOUSE, tmp_path / "WAREHOUSE.MDB")
    assert find_warehouse(str(tmp_path / "model.mdb")) == str(tmp_path / "WAREHOUSE.MDB")
    with pytest.raises(SynergeeError, match="is not a SynerGEE warehouse database"):
        read_tables(M4, str(tmp_path / "model.mdb"))
    with pytest.raises(SynergeeError, match="is not a SynerGEE model database"):
        read_tables(WAREHOUSE)

def test_errors(tmp_path):
    path = tmp_path / "bad.mdb"
    path.write_text("not a database")
    with pytest.raises(SynergeeError, match="is not a Microsoft Access database"):
        read_tables(str(path))
    with pytest.raises(ModelError, match="invalid SynerGEE database: .* is not a Microsoft Access database"):
        synergee.read(Model(), str(path))
    assert not synergee.is_synergee(str(path)) and synergee.is_synergee(M4) and not synergee.is_synergee(WAREHOUSE)
    assert ca.format_of(M4) == "mdb"
    with pytest.raises(ModelError, match="format 'synergee' cannot be written"):
        ca.write(Model(), str(tmp_path / "a.mdb"), "synergee")

#
# read() and the power flow, with module powerflow
#
def _voltage(model, node, phase):
    text = str(model.get_property(node, f"voltage_{phase}")).split()[0]
    nominal = float(str(model.get_property(node, "nominal_voltage")).split()[0])
    if text.endswith("d"):
        magnitude, angle = re.fullmatch(r"([-+]?[\d.e+-]+?)([-+][\d.e+-]+)d", text).groups()
        return float(magnitude) / nominal, float(angle)
    value = complex(text)
    return abs(value) / nominal, math.degrees(cmath.phase(value))

def test_read(powerflow):
    model = Model()
    notes = ca.read(model, M4)      # a SynerGEE database, not a CYME one
    assert notes[-1].startswith("conductors not in the warehouse")
    assert "powerflow" in model.modules and len(model.objects) == 2270
    assert model.globals.getvalue("powerflow::line_capacitance") in (True, "TRUE")
    with pytest.raises(ModelError, match="already exists"):
        synergee.read(model, M4, WAREHOUSE)
    assert len(model.objects) == 2270
    assert len(Model(M4).objects) == 2270

def test_feeder_power_flow(powerflow):
    model = Model()
    model.read_glm('clock { starttime "2020-01-01 00:00:00 UTC"; stoptime "2020-01-01 00:00:00 UTC"; }')
    model.load_module("powerflow")
    objects, _ = build(_feeder())
    model.add_objects(objects)
    runner = Runner(model=model)
    assert runner.returncode == 0, runner.stderr
    assert _voltage(model, "node_F1", "A")[0] == pytest.approx(123 / 120)
    # the manual regulator raises phase A by 2 taps of 0.625%
    up, down = _voltage(model, "node_S4_1", "A")[0], _voltage(model, "node_N2", "A")[0]
    assert up / down == pytest.approx(1 + 2 * 0.00625, abs=1e-4)

def test_sample_power_flow(powerflow):
    model = Model()
    model.read_glm('clock { starttime "2020-01-01 00:00:00 UTC"; stoptime "2020-01-01 00:00:00 UTC"; }')
    synergee.read(model, M4)
    runner = Runner(model=model)
    assert runner.returncode == 0, runner.stderr
    volts = [_voltage(model, name, x)[0] for name, obj in model.objects.items()
        if obj.oclass.name == "node" for x in "ABC" if x in str(obj["phases"])]
    assert 0.79 < min(volts) and max(volts) < 1.001
    power = complex(str(model.get_property("breaker_1000565_3605", "power_in")).split()[0])
    assert abs(power - complex(4.76e6, 3.51e6)) < 0.01e6
