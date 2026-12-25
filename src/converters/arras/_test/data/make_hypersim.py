"""Write `hypersim_case14.json`, a HYPERSIM device extract of the IEEE 14-bus case

    python make_hypersim.py [FOLDER]

The extract is written by hand from `case14.py` in the layout of
`converters.arras._hypersim` (version 1), as the extract script would write
it for a HYPERSIM design built of library blocks: it was not written by
HYPERSIM. Buses 1-5 are at 132 kV and buses 6-14 at 33 kV (`case14.py` has
no base voltages); the per unit values of `case14.py` are turned into the
physical values of the blocks (ohm, H, F per km, kV, MW, Mvar) at 60 Hz on
100 MVA, so `converters.arras.hypersim.read()` must give the case back:

- lines: PI sections with sequence values (zero sequence 3 times the
  positive), one with matrices by phase, one constant parameter line with
  values per mode, one in mH/km and uF/km, one without a type, one found by
  labels only;
- transformers: 2-winding linear transformers with the off-nominal ratio in
  the primary voltage and the impedance on the secondary winding, one with
  a delta winding and magnetizing impedance;
- loads: dynamic loads (`P0`, `Q0`, with `np`, `nq`) and PQ loads with load
  flow (labels only);
- the bus 9 capacitor as a grounded C;
- generators: an AC V source as the swing, synchronous machines as PV
  sources, and the bus 3 condenser as a load flow equivalent (W, var);
- devices that are not converted: a point-on-wave block and a fault.
"""

import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from case14 import case14   # pylint: disable=wrong-import-position,import-error

F = 60.0
W = 2 * math.pi * F
SBASE = 100.0

def kv(bus):
    """Base voltage (kV) of a bus"""
    return 132.0 if bus <= 5 else 33.0

def zb(bus):
    return kv(bus) ** 2 / SBASE

def fmt(values):
    return ",".join(repr(round(float(x), 15)) for x in values)

def main(folder):
    # pylint: disable=too-many-locals,too-many-statements
    ppc = {key: value.tolist() if hasattr(value, "tolist") else value
        for key, value in case14().items()}
    devices = []
    lines = [row for row in ppc["branch"] if not row[8]]
    for k, row in enumerate(lines):
        f, t = int(row[0]), int(row[1])
        length = 50.0 if f <= 5 and t <= 5 else 5.0
        r1 = row[2] * zb(f) / length
        l1 = row[3] * zb(f) / W / length
        c1 = row[4] / zb(f) / W / length
        name = f"PI{k+1}"
        device = {"name": name, "type": "PI Section, 3-ph",
            "pins": {"net_1": f"BUS{f}", "net_2": f"BUS{t}"},
            "parameters": {
                "length": {"value": f"{length}", "unit": "km", "label": "Line Length"},
                "vBase": {"value": repr(kv(f) / math.sqrt(3)), "unit": "kV",
                    "label": "Base voltage (rmsLN)"},
                "fBase": ["60", "Hz"],
                "pBase": ["100", "MVA"],
                "Type": {"value": "Sequence", "label": "Type"},
                "Rseq": [fmt([3 * r1, r1]), "Ohm/km"],
                "Lseq": [fmt([3 * l1, l1]), "H/km"],
                "Cseq": [fmt([c1 / 2, c1]), "F/km"],
            }}
        if k == 1:      # matrices by phase
            del device["parameters"]["Rseq"], device["parameters"]["Lseq"], device["parameters"]["Cseq"]
            device["parameters"]["Type"]["value"] = "Matrix"
            for key, (zero, pos) in {"R": (3*r1, r1), "L": (3*l1, l1), "C": (c1/2, c1)}.items():
                self_, mutual = (zero + 2*pos) / 3, (zero - pos) / 3
                unit = {"R": "Ohm/km", "L": "H/km", "C": "F/km"}[key]
                device["parameters"][key] = [fmt([self_ if i == j else mutual
                    for i in range(3) for j in range(3)]), unit]
            device["pins"] = {"net_1(a,b,c)": f"BUS{f}", "net_2(a,b,c)": f"BUS{t}"}
        elif k == 2:    # constant parameter line, values per mode
            device["type"] = "Constant Param, 3-ph"
            for key in ("Rseq", "Lseq", "Cseq", "Type"):
                del device["parameters"][key]
            device["parameters"]["R"] = [fmt([3*r1, r1, r1]), "Ohm/km"]
            device["parameters"]["L"] = [fmt([3*l1, l1, l1]), "H/km"]
            device["parameters"]["C"] = [fmt([c1/2, c1, c1]), "F/km"]
            device["parameters"]["transp"] = {"value": "Yes", "label": "Continuously transposed line"}
        elif k == 3:    # other units
            device["parameters"]["Lseq"] = [fmt([3e3*l1, 1e3*l1]), "mH/km"]
            device["parameters"]["Cseq"] = [fmt([0.5e6*c1, 1e6*c1]), "uF/km"]
        elif k == 4:    # no type: classified by its pins and parameters
            del device["type"]
        elif k == 5:    # labels only
            device["parameters"] = {
                "p1": {"value": f"{length}", "unit": "km", "label": "Line Length"},
                "p2": {"value": repr(kv(f) / math.sqrt(3)), "unit": "kV",
                    "label": "Base voltage (rmsLN)"},
                "p3": {"value": "60", "unit": "Hz", "label": "Base frequency"},
                "p4": {"value": fmt([3*r1, r1, r1]), "unit": "Ohm/km", "label": "Resistance - R"},
                "p5": {"value": fmt([3*l1, l1, l1]), "unit": "H/km", "label": "Inductance - L"},
                "p6": {"value": fmt([c1/2, c1, c1]), "unit": "F/km", "label": "Capacitance - C"}}
        devices.append(device)
    transformers = [row for row in ppc["branch"] if row[8]]
    for k, row in enumerate(transformers):
        f, t = int(row[0]), int(row[1])
        tap = row[8]
        device = {"name": f"TR{k+1}", "type": "2 Winding 3 Phase Linear Transformer",
            "pins": {"Net_1": f"BUS{f}", "Net_2": f"BUS{t}", "Net_N1": "GND"},
            "parameters": {
                "ConnexPrim": {"value": "Y ground", "label": "Primary connection"},
                "ConnexSec": {"value": "Y ground", "label": "Secondary connection"},
                "pBase": {"value": "100", "unit": "MVA", "label": "Base power (total)"},
                "fBase": {"value": "60", "unit": "Hz", "label": "Base frequency"},
                "V1": {"value": repr(tap * kv(f)), "unit": "kV",
                    "label": "Primary winding - Voltage (rmsLL)"},
                "V2": {"value": repr(kv(t)), "unit": "kV",
                    "label": "Secondary winding - Voltage (rmsLL)"},
                "R1": {"value": "0", "unit": "Ohm", "label": "Primary winding - R1"},
                "L1": {"value": "0", "unit": "H", "label": "Primary winding - L1"},
                "R2": {"value": repr(row[2] * zb(t)), "unit": "Ohm", "label": "Secondary winding - R2"},
                "L2": {"value": repr(row[3] * zb(t) / W), "unit": "H",
                    "label": "Secondary winding - L2"},
            }}
        if k == 0:
            device["parameters"]["ConnexSec"]["value"] = "Delta lag"
            device["parameters"]["Rm"] = {"value": "1e6", "unit": "Ohm", "label": "Rm"}
            device["parameters"]["Lm"] = {"value": "1e4", "unit": "H", "label": "Lm"}
        devices.append(device)
    for row in ppc["bus"]:
        bus = int(row[0])
        if row[2] or row[3]:
            if bus % 2:
                devices.append({"name": f"LOAD{bus}", "type": "Dynamic Load",
                    "pins": {"Net_1": f"BUS{bus}"},
                    "parameters": {"P0": ["%r" % row[2], "MW"], "Q0": ["%r" % row[3], "Mvar"],
                        "U0": "1", "np": "1", "nq": "2", "vBase": [repr(kv(bus)), "kV"]}})
            else:
                devices.append({"name": f"PQ{bus}", "type": "PQ Load with Load-Flow",
                    "pins": {"net_1": f"BUS{bus}"},
                    "parameters": {
                        "a1": {"value": "%r" % (row[2] * 1e3), "unit": "kW", "label": "Active power (P)"},
                        "a2": {"value": "%r" % row[3], "unit": "Mvar", "label": "Reactive power (Q)"},
                        "a3": {"value": repr(kv(bus)), "unit": "kV", "label": "Base voltage"},
                        "a4": {"value": "0", "label": "Np"}, "a5": {"value": "0", "label": "Nq"}}})
        if row[5]:
            devices.append({"name": f"CAP{bus}", "type": "C grounded",
                "pins": {"net_1": f"BUS{bus}"},
                "parameters": {"C": [repr(row[5] / kv(bus) ** 2 / W), "F"]}})
    for k, row in enumerate(ppc["gen"]):
        bus = int(row[0])
        if k == 0:
            devices.append({"name": "SRC1", "type": "AC V Source",
                "pins": {"Net_1": f"BUS{bus}", "Net_2": "GND"},
                "parameters": {
                    "Sbase": {"value": "100", "unit": "MVA", "label": "Base Power (total)"},
                    "vBase": {"value": repr(kv(bus) / math.sqrt(3)), "unit": "kV",
                        "label": "Base voltage (rmsLN)"},
                    "Ampl": {"value": "1.06,1.06,1.06", "unit": "pu", "label": "Amplitude (peak)"},
                    "Angle": {"value": "0,-120,120", "unit": "deg", "label": "Angle"},
                    "LFtype": {"value": "Swing", "label": "Type"},
                    "LFvoltage": {"value": repr(row[5]), "unit": "pu", "label": "Voltage"},
                    "LFangle": {"value": "0", "unit": "deg", "label": "Angle"},
                    "LFP": {"value": "%r" % row[1], "unit": "MW", "label": "P"},
                    "LFQ": {"value": "0", "unit": "Mvar", "label": "Q"}}})
        elif k == 2:
            devices.append({"name": "EQ3", "type": "Load Flow Equivalent",
                "pins": {"Net_1": f"BUS{bus}"},
                "parameters": {
                    "Type": {"value": "PV", "label": "Type"},
                    "Voltage": {"value": repr(row[5]), "unit": "pu", "label": "Voltage"},
                    "Angle": {"value": "0", "unit": "deg", "label": "Angle"},
                    "Qmin": {"value": "%r" % (row[4] * 1e6), "label": "Qmin"},
                    "Qmax": {"value": "%r" % (row[3] * 1e6), "label": "Qmax"},
                    "P": {"value": "%r" % (row[1] * 1e6), "label": "P"},
                    "Q": {"value": "0", "label": "Q"}}})
        else:
            devices.append({"name": f"SM{bus}", "type": "Synchronous Machine (pu Standard)",
                "pins": {"net_1": f"BUS{bus}"},
                "parameters": {
                    "Sbase": {"value": "%r" % row[6], "unit": "MVA", "label": "Base power"},
                    "vBase": {"value": repr(kv(bus)), "unit": "kV", "label": "Base voltage"},
                    "LFtype": {"value": "PV", "label": "Type"},
                    "LFvoltage": {"value": repr(row[5]), "unit": "pu", "label": "Voltage"},
                    "LFP": {"value": "%r" % row[1], "unit": "MW", "label": "P"},
                    "LFQmin": {"value": "%r" % row[4], "unit": "Mvar", "label": "Q minimum limit"},
                    "LFQmax": {"value": "%r" % row[3], "unit": "Mvar", "label": "Q maximum limit"}}})
    devices.append({"name": "POW1", "type": "Point-On-Wave", "pins": {}, "parameters": {}})
    devices.append({"name": "FLT1", "type": "Fault", "pins": {"net_1": "BUS4"}, "parameters": {}})
    extract = {"format": "converters.arras.hypersim", "version": 1, "design": "case14.ecf",
        "hypersim": "written by make_hypersim.py, not by HYPERSIM", "frequency": F,
        "devices": devices}
    with open(os.path.join(folder, "hypersim_case14.json"), "w", encoding="utf-8") as fh:
        json.dump(extract, fh, indent=1)
        fh.write("\n")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else HERE)
