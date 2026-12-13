"""Write the ETAP load flow report test files (`etap/etap_lf.xlsx`, `etap/etap_lf.txt`)

    python make_etap.py FOLDER

A hand-made six-bus network in the layout of the input data pages of an
ETAP load flow report (ETAP 19): bus input data with the four load groups,
generation buses, two-winding transformers (a primary tap, a phase
shift), branch connections (transformers, cables, a tie breaker), and a
LOAD FLOW REPORT page. The voltages of that page are the PYPOWER power
flow (pypower8) of the network as `converters.arras._etap` converts it, so
the files test the reading of the layout, not ETAP's solution. The text
file is the same report with fixed-width columns.
"""

import math
import os
import sys

import openpyxl

from pypower8.runpf import runpf
from pypower8.ppoption import ppoption

from converters.arras._etap import sheet_rows, load_report, report_to_ppc

PAGE = [["Project:", "Converter tests", None, "ETAP", None, "Page:", 1],
    [None, None, None, "19.0.1C"],
    ["Location:", "Test", None, None, None, "Date:", "12-13-2026"],
    ["Filename:", "TEST-LF", None, "Study Case: LF", None, "Config.:", "Normal"]]

BUSES = [
    # ID, type, nominal kV, base kV, constant kVA, constant Z, constant I
    ("Utility Bus", "SWNG", 13.8, 13.8, None, None, None),
    ("Main 4.16", "Load", 4.16, 4.16, (2.0, 1.2), None, None),
    ("MCC-1", "Load", 4.16, 4.16, None, (0.5, 0.3), None),
    ("MCC-1A", "Load", 4.16, 4.16, (0.3, 0.1), None, None),
    ("Gen Bus", "Gen.", 4.16, 4.16, None, None, None),
    ("LV Panel", "Load", 0.48, 0.48, (0.4, 0.25), None, (0.05, 0.02)),
]

GENERATION = [
    # ID, kV, type, % Mag., angle, MW, Mvar, Mvar max, Mvar min
    ("Utility Bus", 13.8, "Swing", 100.0, 0.0, None, None, None, None),
    ("Gen Bus", 4.16, "Voltage Control", 101.0, None, 1.0, None, 1.5, -1.5),
]

TRANSFORMERS = [
    # ID, MVA, prim kV, sec kV, %Z, X/R, prim tap, sec tap, phase shift type, angle
    ("T1", 10.0, 13.8, 4.16, 6.5, 12.0, 2.5, 0.0, "Std Pos. Seq.", 0.0),
    ("T2", 1.5, 4.16, 0.48, 5.75, 6.0, 0.0, 0.0, "Std Pos. Seq.", 30.0),
]

def _rz(mva, z, xr):
    zz = z * 100 / mva
    r = zz / math.sqrt(1 + xr ** 2)
    return r, r * xr, zz

BRANCHES = [
    # ID, type, from bus, to bus, R, X, Z, Y (% on 100 MVA)
    ("T1", "2W XFMR", "Utility Bus", "Main 4.16", *_rz(10.0, 6.5, 12.0), None),
    ("T2", "2W XFMR", "LV Panel", "MCC-1", *_rz(1.5, 5.75, 6.0), None),
    ("C1", "Cable", "Main 4.16", "MCC-1", 2.1, 1.3, math.hypot(2.1, 1.3), 0.0004),
    ("C2", "Cable", "Main 4.16", "Gen Bus", 1.5, 1.0, math.hypot(1.5, 1.0), 0.0002),
    ("CB-T", "Tie Breakr", "MCC-1", "MCC-1A", None, None, None, None),
]

def _round(value, digits):
    return None if value is None else round(value, digits)

def pages(results=None):
    """The report rows (lists of cell values)"""
    rows = PAGE + [[], ["Bus Input Data"], [None, None, None, None, None, None, None, "Load"],
        ["Bus", None, None, None, None, "Initial Voltage", None, "Constant kVA", None, "Constant Z", None,
         "Constant I", None, "Generic"],
        ["ID", "Type", "Nom. kV", "Base kV", "Sub-sys", "%Mag.", "Ang.", "MW", "Mvar", "MW", "Mvar", "MW", "Mvar",
         "MW", "Mvar"]]
    for name, kind, kv, base, kva, z, i in BUSES:
        row = [name, kind, kv, base, 1, 100.0, 0.0]
        for group in (kva, z, i, None):
            row += list(group) if group else [None, None]
        rows.append(row)
    rows += [["Total Number of Buses: 6", None, None, None, None, None, None, 2.7, 1.55, 0.5, 0.3, 0.05, 0.02, 0, 0],
        [], [None, "Generation Bus", None, None, None, "Voltage", None, "Generation", None, None, "Mvar Limits"],
        ["ID", "kV", "Type", "Sub-sys", "%Mag.", "Angle", "MW", "Mvar", "%PF", "Max", "Min"]]
    for name, kv, kind, mag, ang, mw, mvar, qmax, qmin in GENERATION:
        rows.append([name, kv, kind, 1, mag, ang, mw, mvar, None, qmax, qmin])
    rows += [[]] + PAGE + [[], ["2-Winding Transformer Input Data"],
        ["Transformer", None, "Rating", None, None, None, None, "Z Variation", None, None, "% Tap Setting", None,
         "Adjusted", "Phase Shift"],
        ["ID", "Phase", "MVA", "Prim. kV", "Sec. kV", "%Z", "X/R", "+ 5%", "- 5%", "% Tol.", "Prim.", "Sec.", "%Z",
         "Type", "Angle"]]
    for name, mva, prim, sec, z, xr, tp, ts, kind, angle in TRANSFORMERS:
        rows.append([name, "3-Phase", mva, prim, sec, z, xr, 0, 0, 0, tp, ts, z, kind, angle])
    rows += [[]] + PAGE + [[], ["Branch Connections"],
        ["CKT/Branch", None, "Connected Bus ID", None, "% Impedance, Pos. Seq., 100 MVA Base"],
        ["ID", "Type", "From Bus", "To Bus", "R", "X", "Z", "Y"]]
    for name, kind, fbus, tbus, r, x, z, y in BRANCHES:
        rows.append([name, kind, fbus, tbus, _round(r, 2), _round(x, 2), _round(z, 2), y])
    if results is not None:
        rows += [[]] + PAGE + [[], ["LOAD FLOW REPORT"],
            ["Bus", None, "Voltage", None, "Generation", None, "Load", None, "Load Flow"],
            ["ID", "kV", "% Mag.", "Ang.", "MW", "Mvar", "MW", "Mvar", "ID", "MW", "Mvar", "Amp", "%PF", "%Tap"]]
        for name, kv, mag, ang in results:
            rows.append([name, kv, round(mag, 3), round(ang, 1), 0, 0, 0, 0])
            rows.append([None, None, None, None, None, None, None, None, "(flows)", 0.0, 0.0, 0.0, 0.0])
        rows.append(["* Indicates a voltage regulated bus"])
    return rows

def solve():
    """The PYPOWER power flow of the network as converted"""
    data, _ = report_to_ppc(load_report(sheet_rows([pages()])))
    case = {k: v for k, v in data.items() if k != "bus_name"}
    result, success = runpf(case, ppoption(VERBOSE=0, OUT_ALL=0, PF_TOL=1e-10))
    assert success
    names = dict(zip(data["bus_name"], result["bus"]))
    out = []
    for name, _, kv, *_ in BUSES:
        bus = names.get(name, names.get("MCC-1"))
        out.append((name, kv, bus[7] * 100, bus[8]))
    return out

def text(rows):
    """Fixed-width text of the report rows"""
    lines = []
    for row in rows:
        cells = ["" if v is None else str(v) for v in row]
        line = ""
        for n, cell in enumerate(cells):
            line += cell.ljust(24 if n == 0 else 17) if n < len(cells) - 1 else cell
        lines.append(line.rstrip())
    return "\n".join(lines) + "\n"

def main(folder):
    """Write the files"""
    rows = pages(solve())
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Load Flow"
    for row in rows:
        sheet.append(row)
    os.makedirs(os.path.join(folder, "etap"), exist_ok=True)
    book.save(os.path.join(folder, "etap", "etap_lf.xlsx"))
    with open(os.path.join(folder, "etap", "etap_lf.txt"), "w", encoding="utf-8") as fh:
        fh.write(text(rows))

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(__file__))
