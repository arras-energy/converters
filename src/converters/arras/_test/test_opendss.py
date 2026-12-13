"""Tests of `converters.arras.opendss` and `_opendss`

The power flow tests need `module powerflow` (`arras-powerflow`): they run
the IEEE 13- and 123-node feeders of OpenDSS (`data/opendss/`) and
compare the node voltages with OpenDSS's solution of the same scripts
(`data/opendss_voltages.json`, written by `data/make_opendss.py`).
"""

import json
import math
import os
import re

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.opendss as opendss
from converters.arras._opendss import Script, script_to_feeder, number, numbers, matrix, bus_spec, _tokens, DssError

DATA = os.path.join(os.path.dirname(__file__), "data")
IEEE13 = os.path.join(DATA, "opendss", "13Bus", "IEEE13Nodeckt.dss")
IEEE123 = os.path.join(DATA, "opendss", "123Bus", "IEEE123Master.dss")

def _objects(text, folder="."):
    script = Script()
    script.run(text, folder)
    objects, notes = script_to_feeder(script).build()
    return {x["name"]: x for x in objects}, notes

def test_values():
    assert number("(8 1000 /)") == 0.008
    assert number("(.5 1000 /)") == 0.0005
    assert number("(2 sqrt)") == pytest.approx(math.sqrt(2))
    assert number("1e3") == 1000 and number(None, 5) == 5
    assert numbers("[1666 1666]") == [1666, 1666] and numbers("(1, 2, 3)") == [1, 2, 3]
    assert matrix("(1 | 2 3 | 4 5 6)", 3) == [[1, 2, 4], [2, 3, 5], [4, 5, 6]]
    assert matrix("[1 2 | 2 3]", 2) == [[1, 2], [2, 3]]
    assert matrix("[236]", 1) == [[236]]
    assert bus_spec("632.3.2") == ("632", [3, 2]) and bus_spec("SourceBus") == ("sourcebus", [])
    assert _tokens('New Line.a bus1=x rmatrix = (1 | 2 3) "q r"=1') == \
        ["New", "Line.a", "bus1", "=", "x", "rmatrix", "=", "(1 | 2 3)", '"q r"', "=", "1"]
    with pytest.raises(DssError, match="not a number"):
        number("abc")
    with pytest.raises(DssError, match="not a 3x3 matrix"):
        matrix("(1 | 2 3)", 3)

def test_script():
    objects, notes = _objects("""
Clear
New Circuit.t basekv=12.47 pu=1.02 bus1=src angle=30 r1=0.1 x1=0.5 r0=0.2 x0=1 ! comment
New LineCode.lc nphases=2 r1=0.3 x1=0.6 r0=0.6 x0=1.2 c1=10 c0=5 units=kft  // comment
New Line.l1 src.1.3 b.1.3 lc 2 units=mi
New Line.l2 bus1=b.1 bus2=c.1 phases=1 rmatrix=[0.5] xmatrix=[1.0] cmatrix=[10] units=km length=0.5
New Line.sw bus1=b bus2=d switch=yes
New Line.op bus1=b bus2=e
Open Line.op term=1
New XfmrCode.x1 phases=1 windings=2 kvs=[7.2 0.24] kvas=[50 50] %rs=[0.6 0.6] xhl=2
New Transformer.t1 xfmrcode=x1 buses=[c.1 f.1]
New Transformer.t2 like=t1 buses=[b.3 g.3]
~ wdg=2 kv=0.12
New Load.l1 1 c.1 kv=7.2 kw=10 pf=0.9 model=2
New Load.l2 bus1=b.1.3 phases=1 conn=delta kw=30 kvar=10 model=8 zipv=[0.2 0.3 0.5 0.1 0.1 0.8 0.5]
New Load.l3 bus1=d kw=90 kvar=30
New Load.off bus1=d kw=1
Disable Load.off
New Capacitor.c bus1=d kvar=300 kv=12.47
New PVSystem.pv bus1=d kVA=100 Pmpp=100 irradiance=0.5 pf=1
New Storage.st bus1=d kWrated=20 State=DISCHARGING
Edit Load.l3 kw=60
Line.l1.length=3
Solve
Show voltages
""")
    assert objects["node_src_source"]["bustype"] == "SWING"
    # 1.02 pu of 12.47 kV at 30 degrees, behind the source impedance
    assert objects["node_src_source"]["voltage_A"] == "+6359.7+3671.774507j V"
    assert objects["overhead_line_src_source"]["to"] == "node_src"
    assert objects["node_src"]["nominal_voltage"] == f"{12470 / math.sqrt(3):.10g} V"
    line = objects["overhead_line_l1"]
    assert line["phases"] == "ACN" and line["length"] == f"{3 * 1609.344 / 0.3048:.10g} ft"
    config = objects[line["configuration"]]
    z1, z0 = complex(0.3, 0.6), complex(0.6, 1.2)
    assert config["z11"] == f"{(2 * z1 + z0).real / 3 / 304.8 * 1609.344:+.10g}{(2 * z1 + z0).imag / 3 / 304.8 * 1609.344:+.10g}j Ohm/mile"
    assert "z22" not in config and "z33" in config
    l2 = objects[objects["overhead_line_l2"]["configuration"]]
    assert l2["z11"].startswith(f"{0.5 / 1000 * 1609.344:+.10g}")
    assert l2["c11"] == f"{10 * 1609.344 / 1000:.10g} nF/mile"
    assert objects["switch_sw"]["status"] == "CLOSED" and objects["switch_op"]["status"] == "OPEN"
    t1 = objects[objects["transformer_t1"]["configuration"]]
    assert t1["connect_type"] == "SINGLE_PHASE" and t1["secondary_voltage"] == "240 V"
    assert t1["resistance"] == "0.012 pu.Ohm" and t1["reactance"] == "0.02 pu.Ohm"
    assert objects[objects["transformer_t2"]["configuration"]]["secondary_voltage"] == "120 V"
    assert "constant_impedance_A" in objects["load_l1"]
    assert {"constant_impedance_CA", "constant_current_CA", "constant_power_CA"} <= set(objects["load_l2"])
    assert objects["load_l3"]["constant_power_A"] == "+20000+10000j VA"
    assert "load_off" not in objects
    assert objects["load_pvsystem_pv"]["constant_power_A"].startswith("-16666.66")
    assert objects["load_storage_st"]["constant_power_B"].startswith("-6666.66")
    assert objects["capacitor_c"]["capacitor_A"] == "100000 VAr"
    assert notes == ["1 line(s) opened by the script converted as open switches",
        "2 generator, PV system, and storage element(s) converted as constant power loads of opposite sign"]

def _voltage(model, node, phase):
    text = str(model.get_property(f"node_{node}", f"voltage_{phase}")).split()[0]
    magnitude, angle = re.fullmatch(r"([-+]?[\d.e+-]+?)([-+][\d.e+-]+)d", text).groups()
    nominal = float(str(model.get_property(f"node_{node}", "nominal_voltage")).split()[0])
    return float(magnitude) / nominal, float(angle)

@pytest.mark.parametrize("name,path,dv,da", [
    ("ieee13", IEEE13, 2e-4, 0.01),
    ("ieee123", IEEE123, 1e-4, 0.01),
])
def test_power_flow(powerflow, name, path, dv, da): # pylint: disable=unused-argument,redefined-outer-name
    """Within 2e-4 pu and 0.01 degrees of OpenDSS (the regulators' own
    impedance, 0.01 %, is not converted)"""
    runner = pytest.importorskip("arras.runner")
    model = Model()
    model.read_glm('clock { starttime "2020-01-01 00:00:00 UTC"; stoptime "2020-01-01 00:00:00 UTC"; }')
    opendss.read(model, path)
    run = runner.Runner(model=model)
    assert run.returncode == 0, run.stderr
    with open(os.path.join(DATA, "opendss_voltages.json"), encoding="utf-8") as fh:
        expected = json.load(fh)[name]
    compared = 0
    for bus, phases in expected.items():
        if f"node_{bus}" not in model.objects or bus == "610":
            continue   # 610 is behind an ungrounded delta-delta transformer
        for phase, (magnitude, angle) in phases.items():
            got = _voltage(model, bus, phase)
            assert abs(got[0] - magnitude) < dv, (bus, phase, got)
            assert abs((got[1] - angle + 180) % 360 - 180) < da, (bus, phase, got)
            compared += 1
    assert compared > (30 if name == "ieee13" else 250)

def test_read():
    m = Model()
    assert ca.read(m, IEEE13) == ["1 regulators keep the taps of the script (Control MANUAL)"]
    assert ca.format_of("Master.dss") == "dss"
    # the three single-phase regulators between the same buses are one
    assert m.get_property("regulator_650_rg60", "phases") == "ABCN"
    assert m.get_property("regulator_configuration_650_rg60", "tap_pos_A") == "0"

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="unable to read"):
        opendss.read(Model(), str(tmp_path / "none.dss"))
    path = tmp_path / "a.dss"
    path.write_text("New Line.a bus1=x bus2=y\n", encoding="utf-8")
    with pytest.raises(ModelError, match="defines no circuit"):
        opendss.read(Model(), str(path))
    path.write_text("~ x=1\n", encoding="utf-8")
    with pytest.raises(ModelError, match="continues no element"):
        opendss.read(Model(), str(path))
    path.write_text("New Circuit.c\nRedirect none.dss\n", encoding="utf-8")
    with pytest.raises(ModelError, match="unable to read"):
        opendss.read(Model(), str(path))
    path.write_text("New Circuit.c\nNew Line.a bus1=x bus2=y linecode=none\n", encoding="utf-8")
    with pytest.raises(ModelError, match="linecode 'none' is not defined"):
        opendss.read(Model(), str(path))
    path.write_text("New Circuit.c\nEdit Line.b x=1\n", encoding="utf-8")
    with pytest.raises(ModelError, match="'Line.b' is not defined"):
        opendss.read(Model(), str(path))
    path.write_text("New Circuit.c\nNew Line.a bus1=x bus2=y units=furlong\n", encoding="utf-8")
    with pytest.raises(ModelError, match="unit 'furlong' is not known"):
        opendss.read(Model(), str(path))
