"""Tests of `converters.arras.cim`, `_cgmes`, `_cimdist`, and `_feeder`

CGMES: the networks of `data/make_cgmes.py` (written by pypowsybl, solved
by OpenLoadFlow); a PYPOWER power flow of each converted case (with
`pypower8`) is compared with the voltages of its SV profile.

Distribution CIM: CIMHub's extended IEEE 13-node feeder
(`data/cimhub/ieee13x.xml`); a power flow with `arras-powerflow` is
compared with OpenDSS's solution of the same feeder (CIMHub's
`CPYDAR/ieee13x` OpenDSS model, solved with OpenDSS 0.14.5 through
opendssdirect.py 0.9.4: regulator taps fixed at those of the CIM file,
the split-phase house secondary disabled).
"""

import math
import os
import re
import shutil
import zipfile

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.cim as cim
from converters.arras import _pypower
from converters.arras._cgmes import load_rdf, cgmes_to_iidm, by_class, profile_stem, is_cgmes, CimError
from converters.arras._cimdist import cimdist_to_feeder
from converters.arras._feeder import Feeder, FeederError
from converters.arras._iidm import iidm_to_ppc
from converters.arras._test.test_powsybl import solve

DATA = os.path.join(os.path.dirname(__file__), "data")
CGMES = os.path.join(DATA, "cgmes")
IEEE13X = os.path.join(DATA, "cimhub", "ieee13x.xml")

# OpenDSS solution of the IEEE 13-node feeder of CIMHub (pu, degrees)
OPENDSS = {
    "rg60": {"A": (1.06218, -0.012), "B": (1.04978, -120.012), "C": (1.0622, 119.985)},
    "632": {"A": (1.02628, -2.683), "B": (1.02539, -121.194), "C": (1.01997, 117.944)},
    "670": {"A": (1.01707, -3.636), "B": (1.02328, -121.3), "C": (1.00724, 117.314)},
    "671": {"A": (0.99796, -5.586), "B": (1.02201, -121.538), "C": (0.98528, 116.263)},
    "633": {"A": (1.02369, -2.719), "B": (1.02377, -121.202), "C": (1.018, 117.969)},
    "645": {"C": (1.01803, 117.968), "B": (1.01613, -121.377)},
    "646": {"C": (1.01597, 118.012), "B": (1.01441, -121.454)},
    "692": {"A": (0.99796, -5.586), "B": (1.02201, -121.538), "C": (0.98528, 116.263)},
    "675": {"A": (0.99162, -5.831), "B": (1.02424, -121.715), "C": (0.98344, 116.273)},
    "684": {"A": (0.99599, -5.609), "C": (0.98329, 116.162)},
    "611": {"C": (0.98127, 116.015)},
    "652": {"A": (0.99038, -5.534)},
    "650": {"A": (0.99982, -0.011), "B": (0.99987, -120.01), "C": (0.99984, 119.987)},
    "634": {"A": (1.00305, -3.073), "B": (1.00825, -121.361), "C": (1.00239, 117.808)},
}

def _store(*names):
    texts = []
    for name in names:
        with open(os.path.join(CGMES, name), encoding="utf-8") as fh:
            texts.append(fh.read())
    return load_rdf(texts)

def _profiles(stem, profiles=("EQ", "SSH", "TP", "SV")):
    return _store(*(f"{stem}_{x}.xml" for x in profiles))

#
# CGMES
#
@pytest.mark.parametrize("stem,dv,da", [
    ("ieee14", 1e-5, 2e-4),
    ("eurostag_tie_lines", 2e-6, 2e-5),
    # the OpenLoadFlow slack bus of one island holds no regulating generator
    ("four_substations", 2e-6, 0.01),
])
def test_cgmes_power_flow(stem, dv, da):
    data, _ = iidm_to_ppc(cgmes_to_iidm(_profiles(stem))[0])
    result = solve(data)
    compared = 0
    for row, (_, kind, vm, va) in zip(data["bus"], result):
        if kind == 4 or (row[7] == 1 and row[8] == 0):
            continue
        compared += 1
        assert vm == pytest.approx(row[7], abs=dv), row[0]
        assert va == pytest.approx(row[8], abs=da), row[0]
    assert compared >= 3

def test_rdf():
    store = _profiles("eurostag_tie_lines")
    gen = store["GEN"]
    # EQ (rdf:ID) and SSH (rdf:about) attributes of one object, merged
    assert gen["_class"] == "SynchronousMachine" and gen["p"] == "-607"
    assert gen["operatingMode"] == "generator"
    assert len(by_class(store, "TopologicalNode")) == 6
    assert profile_stem("a_b_EQ.xml") == "a_b" and profile_stem("x_SSH_2.xml") == "x"
    assert profile_stem("feeder.xml") is None
    assert is_cgmes(store)
    with pytest.raises(CimError, match="not XML"):
        load_rdf(["<rdf"])
    with pytest.raises(CimError, match="not 'RDF'"):
        load_rdf(["<x/>"])

def test_cgmes_layout():
    network, notes = cgmes_to_iidm(_profiles("eurostag_tie_lines"))
    vls = network["substations"][0]["voltageLevels"]
    assert {x["id"] for x in vls} >= {"VLGEN", "VLHV1", "VLHV2", "VLLOAD"}
    gen = next(x for vl in vls for x in vl.get("generators", []) if x["id"] == "GEN")
    assert gen["targetP"] == 607 and gen["voltageRegulation"]["targetValue"] == 24.5
    # boundary nodes (tie lines) are voltage levels of their own, and the
    # line shunts are at the network ends
    lines = network["lines"]
    assert len(lines) == 4
    assert notes == ["1 regulating tap changer(s) fixed at their current step"]
    # the transformer with a ratio tap changer table at end 1
    tr = network["substations"][-1]["twoWindingsTransformers"][0]
    assert tr["ratioTapChanger"]["steps"][0]["rho"] == pytest.approx(1 / 0.99933377748168)

def test_node_breaker_without_tp():
    """Without the TP profile, buses are made of connectivity nodes and
    closed switches: the same tables as with it, but for bus order and
    voltages"""
    with_tp, _ = iidm_to_ppc(cgmes_to_iidm(_profiles("four_substations"))[0])
    without, _ = iidm_to_ppc(cgmes_to_iidm(_profiles("four_substations", ("EQ", "SSH")))[0])
    assert len(without["bus"]) == len(with_tp["bus"])
    assert sorted(round(x[2], 6) for x in without["bus"]) == sorted(round(x[2], 6) for x in with_tp["bus"])
    assert sorted(round(x[3], 6) for x in without["branch"]) == sorted(round(x[3], 6) for x in with_tp["branch"])
    assert sorted(round(x[1], 6) for x in without["gen"]) == sorted(round(x[1], 6) for x in with_tp["gen"])

@pytest.mark.usefixtures("pypower")
def test_cgmes_read(tmp_path):
    m = Model()
    notes = cim.read(m, os.path.join(CGMES, "ieee14_EQ.xml"))
    assert notes == ["CGMES network (4 documents)"]
    assert len([x for x in m.objects if x.startswith("pp_branch_")]) == 20
    # a zip archive and a folder
    archive = tmp_path / "ieee14.zip"
    with zipfile.ZipFile(archive, "w") as out:
        for name in os.listdir(CGMES):
            if name.startswith("ieee14_"):
                out.write(os.path.join(CGMES, name), name)
    n = Model()
    assert ca.read(n, str(archive)) == notes
    folder = tmp_path / "case"
    folder.mkdir()
    for name in os.listdir(CGMES):
        if name.startswith("eurostag_"):
            shutil.copy(os.path.join(CGMES, name), folder)
    k = Model()
    assert cim.read(k, str(folder))[0] == "CGMES network (4 documents)"
    assert _pypower.to_ppc(k)["bus"][0][1] in (2, 3)

#
# distribution CIM
#
def test_feeder_objects():
    with open(IEEE13X, encoding="utf-8") as fh:
        store = load_rdf([fh.read()])
    assert not is_cgmes(store)
    objects, notes = cimdist_to_feeder(store).build()
    assert notes == ["1 energy source impedance(s) not converted",
        "1 regulators keep the tap positions of the model (Control MANUAL)",
        "1 transformer tank(s) with three windings (center-tapped) not converted",
        "2 photovoltaic and battery connection(s) converted as negative constant power loads",
        "3 load(s) and generator(s) on split-phase (s1, s2) secondaries not converted"]
    by = {x["name"]: x for x in objects}
    assert by["node_sourcebus"]["bustype"] == "SWING"
    assert by["node_650"]["nominal_voltage"] == f"{4160 / math.sqrt(3):.10g} V"
    assert by["node_634"]["nominal_voltage"] == f"{480 / math.sqrt(3):.10g} V"
    reg = by[by["regulator_Reg"]["configuration"]]
    assert (reg["tap_pos_A"], reg["tap_pos_B"], reg["tap_pos_C"]) == ("10", "8", "10")
    assert reg["band_center"] == "2440 V" and reg["regulation"] == "0.1"
    assert by[by["transformer_sub"]["configuration"]]["connect_type"] == "DELTA_GWYE"
    assert float(by["capacitor_cap1"]["capacitor_A"].split()[0]) == pytest.approx(200000)
    assert float(by["capacitor_cap2"]["capacitor_C"].split()[0]) == pytest.approx(100000)
    assert by["capacitor_cap2"]["cap_nominal_voltage"] == "2400 V"
    # loads: delta 671 on phase pairs, delta single phase 692 on C-A,
    # constant current 611, PV as a negative load
    assert set(x for x in by["load_671"] if x.startswith("constant_power")) == \
        {"constant_power_AB", "constant_power_BC", "constant_power_CA"}
    assert "constant_current_CA" in by["load_692"]
    assert "constant_current_C" in by["load_611"]
    assert by["load_school_PhotovoltaicUnit"]["constant_power_A"].startswith("-80000")
    # a line given by a phase impedance matrix
    line = by["overhead_line_650632"]
    assert line["phases"] == "ABCN" and line["length"] == "2000 ft"
    config = by[line["configuration"]]
    assert config["z11"].endswith("Ohm/mile") and config["z12"] == config["z21"]

def _voltage(model, node, phase):
    text = str(model.get_property(f"node_{node}", f"voltage_{phase}")).split()[0]
    magnitude, angle = re.fullmatch(r"([-+]?[\d.e+-]+?)([-+][\d.e+-]+)d", text).groups()
    nominal = float(str(model.get_property(f"node_{node}", "nominal_voltage")).split()[0])
    return float(magnitude) / nominal, float(angle)

def test_distribution_power_flow(powerflow): # pylint: disable=unused-argument,redefined-outer-name
    """The converted feeder solves within 3e-4 pu and 0.02 degrees of
    OpenDSS (the source impedance of OpenDSS's Vsource is not converted)"""
    runner = pytest.importorskip("arras.runner")
    model = Model()
    model.read_glm('clock { starttime "2020-01-01 00:00:00 UTC"; stoptime "2020-01-01 00:00:00 UTC"; }')
    notes = cim.read(model, IEEE13X)
    assert notes[0] == "distribution CIM network (1 documents)"
    run = runner.Runner(model=model)
    assert run.returncode == 0, run.stderr
    for node, phases in OPENDSS.items():
        for phase, (magnitude, angle) in phases.items():
            got = _voltage(model, node, phase)
            assert abs(got[0] - magnitude) < 3e-4, (node, phase, got)
            assert abs((got[1] - angle + 180) % 360 - 180) < 0.02, (node, phase, got)

def test_feeder_errors():
    feeder = Feeder()
    with pytest.raises(FeederError, match="no source"):
        feeder.build()
    feeder.source("a", 4160)
    with pytest.raises(FeederError, match="2x2 matrix for phases ABC"):
        feeder.line("l", "a", "b", "ABC", 10, [[1j, 0], [0, 1j]])
    feeder.switch("switch", "s", "a", "b", "A", "")
    with pytest.raises(FeederError, match="two objects are named 'switch_s'"):
        feeder.switch("switch", "s", "a", "c", "A", "A")
    with pytest.raises(FeederError, match="no rated voltages"):
        feeder.transformer("t", "a", "b", "ABC", "WYE_WYE", 100, 0, 1, 0.01, 0.05)
    feeder.transformer("t", "a", "b", "ABC", "WYE_WYE", 100, 4.16, 0.48, 0, 0)
    objects, notes = feeder.build()
    assert notes == ["1 transformer(s) with zero impedance get 0.0001+0.001j pu"]
    assert {x["name"] for x in objects} >= {"node_a", "node_b", "switch_s", "transformer_t"}

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="unable to read"):
        cim.read(Model(), str(tmp_path / "none.xml"))
    with pytest.raises(ModelError, match="unable to read"):
        cim.read(Model(), str(tmp_path / "none_EQ.xml"))
    (tmp_path / "empty").mkdir()
    with pytest.raises(ModelError, match="holds no CIM documents"):
        cim.read(Model(), str(tmp_path / "empty"))
    path = tmp_path / "bad.xml"
    path.write_text("<rdf:RDF xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'/>", encoding="utf-8")
    with pytest.raises(ModelError, match="invalid CIM network: no topological or connectivity nodes"):
        cim.read(Model(), str(path))
    assert ca.format_of("a.xml") == "cim" and ca.format_of("a.zip") == "cgmes"
